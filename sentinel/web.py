"""Webserver (nur Standardbibliothek) mit JSON-API, Live-Bildern und statischen Dateien."""
import json
import mimetypes
import os
import re
import threading
import time
import uuid
import socketserver
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, unquote, urlparse

from .config import full_url, normalize_stream, split_credentials
from .engine import GRID_H, GRID_W

STATIC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "static")


def _f(v, d, lo, hi):
    try:
        return max(lo, min(hi, float(v)))
    except (TypeError, ValueError):
        return d


class Api:
    def __init__(self, engine, app_ctx):
        self.e = engine
        self.ctx = app_ctx

    # ---------------------------------------------------------------- GET
    def get(self, path, qs):
        e = self.e
        if path == "/api/state":
            st = e.status()
            st["port"] = self.ctx["port"]
            st["port_locked"] = self.ctx["port_locked"]
            st["ui"] = e.cfg.get("ui")
            return st
        if path == "/api/live":
            return e.live
        if path == "/api/meta":
            return dict(version=e.version, grid=[GRID_W, GRID_H])
        if path == "/api/config":
            cfg = e.cfg.get()
            if cfg["mqtt"].get("password"):
                cfg["mqtt"]["password"] = "********"
            for st in cfg["streams"]:
                st["url"] = mask(st.get("url", ""))
                if st.get("password"):
                    st["password"] = "********"
            tg = cfg["storage"].get("target") or {}
            if tg.get("password"):
                tg["password"] = "********"
            return cfg
        if path == "/api/events":
            q = {k: v[0] for k, v in qs.items()}
            return [event_json(r) for r in e.events(q)]
        if path == "/api/alarm_events":
            lim = int(qs.get("limit", ["100"])[0])
            rows = e.store.q("SELECT * FROM alarm_events ORDER BY ts DESC LIMIT ?", (lim,))
            for r in rows:
                r["img"] = "/files/" + r["img"] if r.get("img") else None
            return rows
        if path == "/api/alarms":
            return e.store.q("SELECT * FROM alarms ORDER BY id")
        if path == "/api/stats":
            return e.event_stats()
        if path == "/api/storage":
            return e.media.info()
        if path == "/api/storage/locations":
            locs, ts = e.space.get()
            return dict(ts=ts, locations=locs, sentinel_root=e.media.root)
        if path == "/api/sysmon":
            return e.sysmon.status()
        if path == "/api/storage/devices":
            from .storage import list_block_devices
            return list_block_devices()
        if path == "/api/storage/pending":
            n, b = e.media.pending_elsewhere()
            return dict(files=n, bytes=b)
        if path == "/api/storage/disks":
            from .storage import list_disks
            return list_disks()
        if path == "/api/log":
            return list(e.logbuf)
        if path == "/api/update":
            return e.updater.public()
        raise KeyError("unbekannt")

    # ---------------------------------------------------------------- POST / DELETE
    def post(self, path, body):
        e = self.e
        if path == "/api/config":
            sec, vals = body.get("section"), body.get("values")
            if sec not in ("motion", "storage", "mqtt", "ui", "server", "update"):
                raise ValueError("Bereich unbekannt")
            if sec == "mqtt" and vals.get("password") == "********":
                vals.pop("password")
            if sec == "storage" and isinstance(vals.get("target"), dict):
                tg = vals["target"]
                if tg.get("password") == "********":
                    tg["password"] = (e.cfg.get("storage").get("target") or {}).get("password", "")
                if tg.get("type") not in ("local", "path", "disk", "nas"):
                    raise ValueError("Speicherart unbekannt")
                if tg.get("type") == "path" and (tg.get("path") or "").startswith("/"):
                    from .storage import mount_point_of, mounted_at, blkid
                    mp = mount_point_of(tg["path"]) if os.path.exists(tg["path"]) else "/"
                    tg.pop("uuid", None)
                    tg.pop("mount", None)
                    if mp != "/":
                        dev = mounted_at(mp) or ""
                        if dev.startswith("/dev/"):
                            tg.update(mount=mp, uuid=blkid(dev, "UUID"), fstype=blkid(dev, "TYPE"))
            if sec == "server":
                p = int(vals.get("port", 8098))
                if not 1 <= p <= 65535:
                    raise ValueError("Port ungültig")
                vals = dict(port=p)
            if sec == "motion":
                vals = dict(interval_s=_f(vals.get("interval_s"), 0.3, 0.1, 5),
                            learn_rate=_f(vals.get("learn_rate"), 0.08, 0.005, 0.5),
                            denoise=bool(vals.get("denoise", True)), show_cells=bool(vals.get("show_cells", True)))
            old_root = e.media.root
            if sec == "storage" and isinstance(vals.get("target"), dict):
                e.cfg.update("storage", dict(target=None))     # Ziel komplett ersetzen, nicht mischen
            e.cfg.update(sec, vals)
            if sec == "storage" and "target" in vals:
                ok, msg = e.media.apply()
                if ok and old_root != e.media.root:
                    olds = list(e.cfg.get("storage").get("old_roots") or [])
                    if old_root not in olds and old_root != e.media.local_root:
                        olds.append(old_root)
                        e.cfg.update("storage", dict(old_roots=olds[-5:]))
                    if body.get("migrate"):
                        e.media.migrate_from(old_root, done=e.media.unmount_unused)
                return dict(ok=ok, msg=msg, storage=e.media.info())
            return dict(ok=True)
        if path == "/api/streams/test":
            url = (body.get("url") or "").strip()
            old = next((x for x in e.cfg.get("streams") if x["id"] == body.get("id")), None)
            if old and ("***" in url or not url):
                url = old.get("url", "")
            url, u_user, u_pw = split_credentials(url)
            user = (body.get("user") or "").strip()
            pw = body.get("password") or ""
            if pw == "********":
                pw = (old or {}).get("password", "")
            if not user and not pw and u_user is not None:
                user, pw = u_user, u_pw
            url = full_url(dict(url=url, user=user, password=pw))
            from .streamtest import run_test
            res = run_test(url)
            e.log("Stream-Test %s: %s" % (mask(url), " | ".join(
                "%s %s" % (st["name"], {True: "ok", False: "FEHLER", None: "-"}[st["ok"]]) for st in res["steps"])))
            return res
        if path == "/api/streams":
            lst = []
            for s in body.get("streams", []):
                url = (s.get("url") or "").strip()
                sid = re.sub(r"[^a-zA-Z0-9_-]", "", s.get("id") or "") or "s" + uuid.uuid4().hex[:6]
                old = next((x for x in e.cfg.get("streams") if x["id"] == sid), None)
                if url == "********" or (old and "***" in url and url == mask(old.get("url", ""))):
                    url = old["url"] if old else ""
                # Zugangsdaten: eigene Felder; in der URL eingetragene werden in die Felder uebernommen
                url, u_user, u_pw = split_credentials(url)
                user = (s.get("user") or "").strip()[:200]
                pw = s.get("password") or ""
                if pw == "********":
                    pw = (old or {}).get("password", "")
                if not user and not pw and u_user is not None:
                    user, pw = u_user, u_pw
                mk = re.sub(r"[^0-9a-fA-F]", "", s.get("mask") or "")[:GRID_W * GRID_H // 4]
                lst.append(normalize_stream(dict(
                    id=sid, name=(s.get("name") or sid).strip()[:60], url=url, user=user, password=pw[:500],
                    enabled=bool(s.get("enabled", True)),
                    analysis="off" if s.get("analysis") == "off" else "motion",
                    motion_pct=_f(s.get("motion_pct"), 0.5, 0.01, 50),
                    motion_level=int(_f(s.get("motion_level"), 18, 4, 80)),
                    motion_frames=int(_f(s.get("motion_frames"), 2, 1, 20)),
                    motion_quiet_s=_f(s.get("motion_quiet_s"), 8, 1, 300),
                    motion_cooldown_s=_f(s.get("motion_cooldown_s"), 10, 0, 3600),
                    mask=mk if mk.strip("0") else "",
                    record="motion" if s.get("record") == "motion" else "off",
                    record_s=int(_f(s.get("record_s"), 15, 3, 600)),
                    record_pre_s=int(_f(s.get("record_pre_s"), 0, 0, 60)),
                    record_extend=bool(s.get("record_extend", True)),
                    record_max_s=int(_f(s.get("record_max_s"), 60, 5, 1800)),
                    fps=_f(s.get("fps"), 3, 0.2, 15), width=int(_f(s.get("width"), 640, 160, 1920)),
                    keyframes_only=bool(s.get("keyframes_only")), hwaccel=bool(s.get("hwaccel")),
                    transport=s.get("transport") if s.get("transport") in ("auto", "tcp", "udp") else "auto")))
            e.cfg.update("streams", lst)
            e.sync_streams()
            return dict(ok=True)
        if path == "/api/purge":
            return dict(ok=True, deleted=e.purge(alarms=bool(body.get("alarms"))))
        if path == "/api/events/delete":
            ids = body.get("ids")
            n = e.delete_events(None if ids == "alle" else [int(i) for i in ids or []])
            return dict(ok=True, deleted=n)
        if path == "/api/storage/test":
            return e.media.test(body.get("target") or {})
        if path == "/api/storage/migrate":
            others = [r for r in e.media.roots()[1:]]
            if not e.media.migrate_from(others):
                return dict(ok=False, msg="Nichts zu verschieben oder Umzug läuft bereits")
            return dict(ok=True)
        if path == "/api/storage/rescan":
            return dict(ok=True, added=e.rescan_media(force=True))
        if path == "/api/storage/usb_rescan":
            from .storage import usb_rescan
            ok = usb_rescan(e.log)
            time.sleep(3)
            e.media.apply()
            return dict(ok=ok, storage=e.media.info())
        if path == "/api/storage/migrate/cancel":
            e.media.cancel_migration()
            return dict(ok=True)
        if path == "/api/storage/format":
            if body.get("confirm") != "FORMATIEREN":
                raise ValueError("Bestätigung fehlt")
            st = e.media.format_disk(body.get("dev") or "", body.get("fs") or "ext4",
                                     use_after=bool(body.get("use", True)))
            return dict(ok=True, formatting=st)
        if path == "/api/sysmon/install":
            e.sysmon.install()
            return dict(ok=True)
        if path == "/api/sysmon/restart":
            e.sysmon.restart()
            return dict(ok=True)
        if path == "/api/sysmon/mqtt":
            e.sysmon.adopt_mqtt(e.cfg.get("mqtt"))
            return dict(ok=True)
        if path == "/api/system/power":
            act = body.get("action")
            if act not in ("shutdown", "reboot"):
                raise ValueError("unbekannte Aktion")
            e.log("%s über die Weboberfläche ausgelöst" % ("Herunterfahren" if act == "shutdown" else "Neustart des Geräts"))
            threading.Thread(target=e.power, args=(act,), daemon=True).start()
            return dict(ok=True)
        if path == "/api/alarms":
            f = dict(name=(body.get("name") or "Alarm").strip()[:80], enabled=1 if body.get("enabled", True) else 0,
                     stream=re.sub(r"[^a-zA-Z0-9_-]", "", body.get("stream") or ""),
                     min_area=_f(body.get("min_area"), 0, 0, 100), min_count=int(_f(body.get("min_count"), 1, 1, 1000)),
                     window_min=_f(body.get("window_min"), 10, 0.1, 100000),
                     min_streams=int(_f(body.get("min_streams"), 1, 1, 50)),
                     cooldown_min=_f(body.get("cooldown_min"), 10, 0, 100000),
                     time_from=(body.get("time_from") or "").strip()[:5], time_to=(body.get("time_to") or "").strip()[:5],
                     mqtt=1 if body.get("mqtt", True) else 0, webhook=(body.get("webhook") or "").strip(),
                     sound=1 if body.get("sound", True) else 0)
            for k in ("time_from", "time_to"):
                if f[k] and not re.match(r"^([01]?\d|2[0-3]):[0-5]\d$", f[k]):
                    raise ValueError("Uhrzeit im Format HH:MM angeben")
            if body.get("id"):
                e.store.x("UPDATE alarms SET %s WHERE id=?" % ", ".join(k + "=?" for k in f),
                          list(f.values()) + [int(body["id"])])
                e.cooldown.pop(int(body["id"]), None)
                return dict(ok=True, id=int(body["id"]))
            aid = e.store.x("INSERT INTO alarms(%s) VALUES(%s)" % (",".join(f), ",".join("?" * len(f))),
                            list(f.values()))
            return dict(ok=True, id=aid)
        m = re.match(r"^/api/alarms/(\d+)/test$", path)
        if m:
            return dict(ok=e.test_alarm(int(m.group(1))))
        if path == "/api/alarm_events/ack":
            if body.get("all"):
                e.store.x("UPDATE alarm_events SET ack=1 WHERE ack=0")
            else:
                ids = [int(i) for i in body.get("ids", [])]
                if ids:
                    e.store.x("UPDATE alarm_events SET ack=1 WHERE id IN (%s)" % ",".join(map(str, ids)))
            return dict(ok=True)
        if path == "/api/alarm_events/clear":
            e.store.x("DELETE FROM alarm_events")
            return dict(ok=True)
        if path == "/api/cleanup":
            threading.Thread(target=e.cleanup, daemon=True).start()
            return dict(ok=True)
        if path == "/api/mqtt/test":
            cfg = e.cfg.get("mqtt")
            ok = e.mqtt.publish(cfg, "%s/test" % (cfg.get("prefix") or "sentinel2").strip("/"),
                                json.dumps(dict(text="Sentinel MK2 Test", time=time.strftime("%H:%M:%S"))))
            return dict(ok=ok, error=e.mqtt.last_error)
        if path == "/api/update/check":
            return e.updater.check()
        if path == "/api/update/install":
            if not e.updater.start_update(force=bool(body.get("force"))):
                raise ValueError("Update läuft bereits")
            return dict(ok=True)
        if path == "/api/restart":
            threading.Thread(target=self.ctx["restart"], daemon=True).start()
            return dict(ok=True)
        raise KeyError("unbekannt")

    def delete(self, path, qs):
        e = self.e
        m = re.match(r"^/api/alarms/(\d+)$", path)
        if m:
            e.store.x("DELETE FROM alarms WHERE id=?", (int(m.group(1)),))
            return dict(ok=True)
        raise KeyError("unbekannt")


def event_json(r):
    return dict(id=r["id"], ts=r["ts"], ts_end=r["ts_end"], stream=r["stream_id"], stream_name=r["stream_name"],
                kind=r["kind"], label=r["label"], area=r["area"],
                box=[r["x1"], r["y1"], r["x2"], r["y2"]] if r["x1"] is not None else None,
                img="/files/" + r["img"] if r["img"] else None,
                clip="/clips/" + r["clip"] if r["clip"] else None, clip_dur=r["clip_dur"],
                clip_size=r["clip_size"], recording=bool(r["rec"]))


def mask(url):
    return re.sub(r"(://[^:/@]+:)[^@]*@", r"\1***@", url or "")


def make_handler(engine, api):
    class H(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        server_version = "SentinelMK2"

        def log_message(self, fmt, *args):
            pass

        def _json(self, code, obj):
            b = json.dumps(obj, ensure_ascii=False, default=str).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(b)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(b)

        def _file(self, path, cache=False, download=False):
            if not os.path.isfile(path):
                return self._json(404, dict(error="nicht gefunden"))
            ct = mimetypes.guess_type(path)[0] or "application/octet-stream"
            if path.endswith(".mp4"):
                ct = "video/mp4"
            if ct.startswith("text/") or ct.endswith("javascript"):
                ct += "; charset=utf-8"
            size = os.path.getsize(path)
            start, end = 0, size - 1
            rng = self.headers.get("Range")
            m = re.match(r"bytes=(\d*)-(\d*)", rng or "")
            partial = bool(m) and size > 0
            if partial:
                if m.group(1):
                    start = int(m.group(1))
                    if m.group(2):
                        end = min(size - 1, int(m.group(2)))
                elif m.group(2):
                    start = max(0, size - int(m.group(2)))
                if start > end:
                    self.send_response(416)
                    self.send_header("Content-Range", "bytes */%d" % size)
                    self.end_headers()
                    return
            self.send_response(206 if partial else 200)
            self.send_header("Content-Type", ct)
            self.send_header("Accept-Ranges", "bytes")
            if partial:
                self.send_header("Content-Range", "bytes %d-%d/%d" % (start, end, size))
            self.send_header("Content-Length", str(end - start + 1))
            self.send_header("Cache-Control", "max-age=86400" if cache else "no-cache")
            if download:
                self.send_header("Content-Disposition", 'attachment; filename="%s"' % os.path.basename(path))
            self.end_headers()
            with open(path, "rb") as f:
                f.seek(start)
                left = end - start + 1
                while left > 0:
                    chunk = f.read(min(262144, left))
                    if not chunk:
                        break
                    try:
                        self.wfile.write(chunk)
                    except (BrokenPipeError, ConnectionResetError):
                        return
                    left -= len(chunk)

        def _bytes(self, data, ct, idx=None):
            self.send_response(200)
            self.send_header("Content-Type", ct)
            if idx is not None:
                self.send_header("X-Frame", str(idx))
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def _body(self):
            n = int(self.headers.get("Content-Length") or 0)
            if n <= 0:
                return {}
            return json.loads(self.rfile.read(n).decode("utf-8") or "{}")

        def do_GET(self):
            u = urlparse(self.path)
            path = unquote(u.path)
            qs = parse_qs(u.query)
            try:
                if path in ("/", "/index.html"):
                    return self._file(os.path.join(STATIC, "index.html"))
                if path.startswith("/static/"):
                    p = os.path.normpath(os.path.join(STATIC, path[8:]))
                    if not p.startswith(STATIC):
                        return self._json(403, dict(error="verboten"))
                    return self._file(p)
                if path.startswith("/files/"):
                    p = engine.media.find("snaps", path[7:])
                    if not p:
                        return self._json(403, dict(error="verboten"))
                    return self._file(p, cache=True)
                if path.startswith("/clips/"):
                    p = engine.media.find("clips", path[7:])
                    if not p:
                        return self._json(403, dict(error="verboten"))
                    return self._file(p, cache=True, download=qs.get("dl", [""])[0] == "1")
                m = re.match(r"^/api/stream/([\w-]+)\.mjpg$", path)
                if m:
                    return self._mjpeg(m.group(1))
                m = re.match(r"^/api/stream/([\w-]+)\.jpg$", path)
                if m:
                    w = engine.workers.get(m.group(1))
                    jj = None
                    if w:
                        after = qs.get("after", [""])[0]
                        jj = w.wait_jpeg(int(after), timeout=4) if after.lstrip("-").isdigit() else w.latest_jpeg()
                    j = jj[2] if jj else None
                    idx = jj[0] if jj else None
                    if not j:
                        return self._json(404, dict(error="kein Bild"))
                    return self._bytes(j, "image/jpeg", idx)
                if path.startswith("/api/"):
                    return self._json(200, api.get(path, qs))
                return self._json(404, dict(error="nicht gefunden"))
            except KeyError as ex:
                return self._json(404, dict(error=str(ex).strip("'")))
            except (BrokenPipeError, ConnectionResetError):
                pass
            except Exception as ex:
                engine.log("HTTP GET %s: %s" % (path, ex))
                try:
                    return self._json(500, dict(error=str(ex)))
                except Exception:
                    pass

        def _mjpeg(self, sid):
            w = engine.workers.get(sid)
            if not w:
                return self._json(404, dict(error="Stream unbekannt"))
            self.send_response(200)
            self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=sentinelframe")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Connection", "close")
            self.end_headers()
            self.close_connection = True
            last = None
            t_end = time.time() + 3600
            try:
                while time.time() < t_end:
                    j = w.wait_jpeg(last, timeout=5)
                    if engine.workers.get(sid) is not w:
                        break
                    if not j or j[0] == last:
                        continue
                    last = j[0]
                    data = j[2]
                    self.wfile.write(b"--sentinelframe\r\nContent-Type: image/jpeg\r\nContent-Length: %d\r\n\r\n"
                                     % len(data) + data + b"\r\n")
                    self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError, OSError):
                pass

        def _write(self, fn):
            u = urlparse(self.path)
            path = unquote(u.path)
            try:
                return self._json(200, fn(path, u))
            except KeyError as ex:
                return self._json(404, dict(error=str(ex).strip("'")))
            except ValueError as ex:
                return self._json(400, dict(error=str(ex)))
            except Exception as ex:
                engine.log("HTTP %s %s: %s" % (self.command, path, ex))
                return self._json(500, dict(error=str(ex)))

        def do_POST(self):
            return self._write(lambda p, u: api.post(p, self._body()))

        def do_DELETE(self):
            return self._write(lambda p, u: api.delete(p, parse_qs(u.query)))

    return H


class Server(socketserver.ThreadingMixIn, HTTPServer):
    """Mehrere Anfragen gleichzeitig (ThreadingHTTPServer gibt es erst ab Python 3.7 - so laeuft es auch mit 3.6)."""
    daemon_threads = True
    allow_reuse_address = True
