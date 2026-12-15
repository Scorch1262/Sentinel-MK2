"""Kern von Sentinel MK2: Streams, Bewegungserkennung, Ereignisse, Videoaufnahmen, Alarme, Aufraeumen.

Keine KI, keine GPU: Jedes Kamerabild wird verkleinert (256x144 Graustufen, liefert ffmpeg direkt)
mit einem selbst lernenden Hintergrundbild verglichen. Bewegte Pixel werden zu Bereichen
zusammengefasst und im Live-Bild rot umrahmt. Ab dem eingestellten Anteil bewegter Bildflaeche
entsteht ein Ereignis (Bild + optional Video), auf das Alarmregeln reagieren koennen.
"""
import collections
import json
import os
import subprocess
import threading
import time
import traceback
import urllib.request

import numpy as np

from . import sysinfo
from .config import full_url
from .mqtt import MqttSender
from .recorder import Recorder
from .storage import MediaStore, SpaceMonitor, topic_name
from .store import Store
from .streams import MOTION_H, MOTION_W, StreamWorker, decoder_info, find_ffmpeg, mask_url
from .sysmon import SysMon

# Raster fuer ausgeblendete Bereiche und fuer die Bereichsbildung (je Zelle 8x8 Pixel)
GRID_W, GRID_H = 32, 18
CELL = MOTION_W // GRID_W
MOTION_COLOR = "#ff4d4f"

try:
    import cv2  # optional: etwas schnellere Rauschunterdrueckung
except Exception:  # pragma: no cover
    cv2 = None


def _clip_duration(path):
    try:
        from .recorder import _duration
        return _duration(path) if path and os.path.exists(path) else None
    except Exception:
        return None


def stream_mode(sc):
    """Analyse eines Streams: motion (Bewegungserkennung) | off (nur Live-Bild)"""
    return "off" if sc.get("analysis") == "off" else "motion"


def mask_to_grid(hexmask):
    """Hex-Zeichenkette (GRID_W*GRID_H Bits) -> bool-Array GRID_H x GRID_W (True = ausgeblendet)."""
    g = np.zeros((GRID_H, GRID_W), bool)
    if not hexmask:
        return g
    try:
        bits = bin(int(hexmask, 16))[2:].zfill(GRID_W * GRID_H)[-GRID_W * GRID_H:]
        g = np.array([c == "1" for c in bits], bool).reshape(GRID_H, GRID_W)
    except ValueError:
        pass
    return g


def fmt_dur(minutes):
    m = float(minutes or 0)
    if m < 60:
        return "%g min" % m
    return "%g h" % (m / 60.0)


def _hm(s):
    try:
        h, m = (s or "").strip().split(":")
        return int(h) * 60 + int(m)
    except Exception:
        return None


def in_time_window(rule, ts):
    a, b = _hm(rule.get("time_from")), _hm(rule.get("time_to"))
    if a is None or b is None or a == b:
        return True
    t = time.localtime(ts)
    now = t.tm_hour * 60 + t.tm_min
    return a <= now < b if a < b else (now >= a or now < b)


class Engine:
    @property
    def snap_dir(self):
        """aktiver Ordner fuer neue Bilder (Datenordner, Festplatte oder Netzwerkspeicher)"""
        return self.media.snap_dir

    def __init__(self, base_dir, config, version):
        self.base = base_dir
        self.cfg = config
        self.version = version
        self.data_dir = os.path.join(base_dir, "data")
        for d in (self.data_dir, os.path.join(self.data_dir, "snaps")):
            os.makedirs(d, exist_ok=True)
        self.logbuf = collections.deque(maxlen=300)
        self.media = MediaStore(config, self.data_dir, self.log)
        self.space = SpaceMonitor(self.media, self.log, interval=2.0)
        self.mq_sent = {}
        self.mq_full = 0.0
        self.last_motion_ts = {}
        self.recorder = Recorder(self.log, self.data_dir)
        self.sysmon = SysMon(self.log)
        self.sysmon.startup_check()
        self.store = Store(os.path.join(self.data_dir, "sentinel.db"))
        self.store.x("UPDATE events SET rec=0 WHERE rec=1")      # beim Beenden unterbrochene Aufnahmen
        self.media.on_ready = self.rescan_media
        if self.media.state != "ersatz":
            threading.Thread(target=self.rescan_media, daemon=True).start()
        self.mqtt = MqttSender()
        self.workers = {}
        self.bg = {}                # stream_id -> Hintergrund (float32, MOTION_H x MOTION_W)
        self.area = {}              # stream_id -> (ts, bewegte Flaeche in %)
        self.mot = {}               # stream_id -> Zustand der Ereignisbildung
        self.live = {}              # stream_id -> Overlay fuer die Live-Ansicht
        self.last_proc = {}         # stream_id -> (idx, ts)
        self.masks = {}             # stream_id -> (hex, bool-Maske MOTION_H x MOTION_W, aktive Pixel)
        self.mot_ms = collections.deque(maxlen=50)
        self.engine_error = ""
        self.cooldown = {}          # alarm_id -> ts
        self.fired = collections.deque(maxlen=500)   # (alarm_id, event_id) - nur einmal je Ereignis
        self.alarm_seq = 0
        self.stop_ev = threading.Event()
        self.lock = threading.RLock()
        self.clean_lock = threading.Lock()
        self.started = time.time()
        self.updater = None          # wird von app.py gesetzt

    # ------------------------------------------------------------------
    def log(self, msg):
        line = "[%s] %s" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg)
        self.logbuf.append(line)
        print(line, flush=True)

    def start(self):
        self.log("Sentinel MK2 v%s startet (Daten: %s)" % (self.version, self.data_dir))
        self.log("Gerät: %s · %s" % (sysinfo.platform_name(), sysinfo.cpu_name()))
        if not find_ffmpeg():
            self.log("WARNUNG: ffmpeg fehlt - Ubuntu/Debian: sudo apt install ffmpeg · OpenWrt: opkg install ffmpeg")
        self.sync_streams()
        threading.Thread(target=self._motion_loop, daemon=True).start()
        threading.Thread(target=self._housekeeping, daemon=True).start()
        threading.Thread(target=self._status_loop, daemon=True).start()

    # ------------------------------------------------------------------
    # Streams
    # ------------------------------------------------------------------
    def sync_streams(self):
        want = {s["id"]: s for s in self.cfg.get("streams") if s.get("enabled", True)}
        with self.lock:
            for sid in list(self.workers):
                w = self.workers[sid]
                if sid not in want or self._stream_sig(w.cfg) != self._stream_sig(self._conn_cfg(want[sid])):
                    w.stop()
                    del self.workers[sid]
                    self.live.pop(sid, None)
                    self.bg.pop(sid, None)
                elif w.cfg.get("name") != want[sid].get("name"):
                    w.cfg["name"] = want[sid].get("name")
            for sid, s in want.items():
                if sid not in self.workers:
                    w = StreamWorker(self._conn_cfg(s), self.log)
                    self.workers[sid] = w
                    w.start()

    @staticmethod
    def _conn_cfg(s):
        """Stream-Einstellungen mit fertiger Adresse (Benutzer/Kennwort eingesetzt) fuer ffmpeg."""
        return dict(s, url=full_url(s))

    @staticmethod
    def _stream_sig(s):
        return json.dumps({k: s.get(k) for k in ("url", "fps", "width", "keyframes_only", "transport", "jpeg_q",
                                                 "hwaccel")}, sort_keys=True)

    def stream_cfg(self, sid):
        for s in self.cfg.get("streams"):
            if s["id"] == sid:
                return s
        return {}

    # ------------------------------------------------------------------
    # Bewegungserkennung
    # ------------------------------------------------------------------
    def _motion_loop(self):
        rr = 0
        while not self.stop_ev.is_set():
            try:
                mc = self.cfg.get("motion")
                with self.lock:
                    ws = list(self.workers.values())
                if not ws:
                    time.sleep(0.5)
                    continue
                did = False
                for k in range(len(ws)):
                    w = ws[(rr + k) % len(ws)]
                    sc = self.stream_cfg(w.id)
                    if stream_mode(sc) == "off":
                        self.live.pop(w.id, None)
                        continue
                    g = w.latest_gray()
                    if g is None or time.time() - g[1] > 10:
                        continue
                    lp = self.last_proc.get(w.id)
                    if lp and (lp[0] == g[0] or time.time() - lp[1] < float(mc.get("interval_s", 0.3))):
                        continue
                    rr = (rr + k + 1) % len(ws)
                    self.last_proc[w.id] = (g[0], time.time())
                    t0 = time.time()
                    self._analyze(w, g[2], sc, mc)
                    self.mot_ms.append((time.time() - t0) * 1000)
                    did = True
                    break
                if not did:
                    time.sleep(0.05)
            except Exception as e:
                self.engine_error = "Analysefehler: %s" % e
                self.log(self.engine_error)
                traceback.print_exc()
                time.sleep(2)

    def _mask(self, sid, hexmask):
        """Ausgeblendete Bereiche als Pixelmaske (gecacht je Stream)."""
        m = self.masks.get(sid)
        if m is None or m[0] != hexmask:
            grid = mask_to_grid(hexmask)
            full = np.repeat(np.repeat(grid, CELL, axis=0), CELL, axis=1)[:MOTION_H, :MOTION_W]
            active = max(1, int((~full).sum()))
            m = (hexmask, full if grid.any() else None, active)
            self.masks[sid] = m
        return m

    @staticmethod
    def _denoise(m):
        """Einzelne bewegte Pixel entfernen (Rauschen, Regen): Pixel bleibt nur mit mind. 3 bewegten Nachbarn."""
        if cv2 is not None:
            k = np.ones((3, 3), np.uint8)
            return cv2.morphologyEx(m.astype(np.uint8), cv2.MORPH_OPEN, k).astype(bool)
        p = np.pad(m, 1, mode="constant").astype(np.uint8)
        n = (p[:-2, :-2] + p[:-2, 1:-1] + p[:-2, 2:] + p[1:-1, :-2] + p[1:-1, 2:]
             + p[2:, :-2] + p[2:, 1:-1] + p[2:, 2:])
        return m & (n >= 3)

    @staticmethod
    def _regions(m, min_cells=1):
        """Bewegte Bereiche: Raster 32x18, zusammenhaengende Zellen -> Rahmen (relativ 0..1), groesste zuerst."""
        cells = m.reshape(GRID_H, CELL, GRID_W, CELL).sum(axis=(1, 3))
        on = cells >= max(2, CELL * CELL // 10)
        if not on.any():
            return []
        seen = np.zeros_like(on)
        out = []
        ys, xs = np.nonzero(on)
        for y0, x0 in zip(ys.tolist(), xs.tolist()):
            if seen[y0, x0]:
                continue
            stack = [(y0, x0)]
            seen[y0, x0] = True
            x1 = x2 = x0
            y1 = y2 = y0
            n = 0
            px = 0
            while stack:
                y, x = stack.pop()
                n += 1
                px += int(cells[y, x])
                x1, x2, y1, y2 = min(x1, x), max(x2, x), min(y1, y), max(y2, y)
                for dy in (-1, 0, 1):
                    for dx in (-1, 0, 1):
                        yy, xx = y + dy, x + dx
                        if 0 <= yy < GRID_H and 0 <= xx < GRID_W and on[yy, xx] and not seen[yy, xx]:
                            seen[yy, xx] = True
                            stack.append((yy, xx))
            if n >= min_cells:
                out.append(dict(box=(x1 / float(GRID_W), y1 / float(GRID_H), (x2 + 1) / float(GRID_W),
                                     (y2 + 1) / float(GRID_H)), px=px, cells=n))
        out.sort(key=lambda r: -r["px"])
        return out

    def _analyze(self, w, gray, sc, mc):
        now = time.time()
        g = gray.astype(np.float32)
        bg = self.bg.get(w.id)
        if bg is None or bg.shape != g.shape:
            self.bg[w.id] = g
            self.live[w.id] = dict(ts=now, boxes=[], idle=True, area=0.0)
            return
        _, mask, active = self._mask(w.id, sc.get("mask") or "")
        diff = np.abs(g - bg)
        # Helligkeitsaenderung des ganzen Bildes (Wolke, IR-Umschaltung, Autobelichtung) herausrechnen
        diff = np.abs(diff - float(np.median(diff)))
        m = diff > float(sc.get("motion_level", 18) or 18)
        if mask is not None:
            m &= ~mask
        if mc.get("denoise", True):
            m = self._denoise(m)
        # Hintergrund laufend anpassen (gleichmaessig: so verschwinden "Geister" an Stellen, die ein Objekt
        # verlassen hat, nach wenigen Sekunden; ein stehengebliebenes Objekt wird Teil des Hintergrunds)
        lr = max(0.005, min(0.5, float(mc.get("learn_rate", 0.08) or 0.08)))
        bg += (g - bg) * lr
        area = float(m.sum()) * 100.0 / active
        self.area[w.id] = (now, area)
        thr = float(sc.get("motion_pct", 0.5) or 0.5)
        regs = self._regions(m) if area > 0 else []
        # nur nennenswerte Bereiche (mind. 10 % der Gesamtbewegung bzw. der Schwelle)
        tot = float(sum(r["px"] for r in regs)) or 1.0
        regs = [r for r in regs if r["px"] >= 0.1 * tot][:8]
        box = None
        if regs:
            box = (min(r["box"][0] for r in regs), min(r["box"][1] for r in regs),
                   max(r["box"][2] for r in regs), max(r["box"][3] for r in regs))
        st = self._motion_step(w, now, sc, area, box)
        boxes = []
        if area >= thr and regs:
            show = regs if mc.get("show_cells", True) else [dict(box=box, px=tot)]
            for i, r in enumerate(show):
                b = r["box"]
                boxes.append(dict(x1=b[0], y1=b[1], x2=b[2], y2=b[3], color=MOTION_COLOR,
                                  label=("Bewegung %.1f %%" % area) if i == 0 else ""))
        self.live[w.id] = dict(ts=now, boxes=boxes, idle=area < thr, area=round(area, 2),
                               event=st.get("event") if st.get("active") else None)

    def _motion_step(self, w, now, sc, area, box):
        """Bewegung auswerten: Ereignis anlegen (mit Bild), Aufnahme starten/verlaengern, Alarme pruefen."""
        st = self.mot.setdefault(w.id, dict(active=False, hits=0, last=0.0, event=None, area=0.0, checked=0.0))
        thr = float(sc.get("motion_pct", 0.5) or 0.5)
        moving = area >= thr and box is not None
        if moving:
            st["hits"] += 1
            st["last"] = now
            self.last_motion_ts[w.id] = now
            self.recorder.touch(w.id)
        else:
            st["hits"] = 0
        need = max(1, int(sc.get("motion_frames", 2) or 2))
        if not st["active"] and st["hits"] >= need and \
                now - st.get("ended", 0) >= float(sc.get("motion_cooldown_s", 10) or 0):
            st.update(active=True, area=area, checked=now)
            st["event"] = self._new_event(w, now, area, box, sc)
            if st["event"]:
                self._check_alarms(st["event"], now)
        elif st["active"]:
            if moving and st["event"]:
                if area > st["area"]:
                    st["area"] = area
                    self.store.x("UPDATE events SET ts_end=?, area=?, x1=?, y1=?, x2=?, y2=? WHERE id=?",
                                 (now, area, box[0], box[1], box[2], box[3], st["event"]))
                    if now - st["checked"] >= 1.0:      # groessere Flaeche: Regeln mit Mindestflaeche
                        st["checked"] = now
                        self._check_alarms(st["event"], now)
                else:
                    self.store.x("UPDATE events SET ts_end=? WHERE id=?", (now, st["event"]))
                # Dauerbewegung: Aufnahme hat ihre Hoechstlaenge erreicht -> naechstes Ereignis mit neuem Video
                if (sc.get("record") or "off") == "motion" and not self.recorder.busy(w.id) and \
                        self.store.q("SELECT 1 FROM events WHERE id=? AND rec=0 AND clip IS NOT NULL",
                                     (st["event"],), one=True):
                    st.update(area=area, checked=now)
                    st["event"] = self._new_event(w, now, area, box, sc)
                    if st["event"]:
                        self._check_alarms(st["event"], now)
            if now - st["last"] > float(sc.get("motion_quiet_s", 8) or 8):
                st.update(active=False, ended=now, event=None)
        return st

    def _new_event(self, w, now, area, box, sc):
        day = time.strftime("%Y-%m-%d", time.localtime(now))
        stamp = time.strftime("%H%M%S", time.localtime(now)) + "_%03d" % int((now % 1) * 1000)
        img_rel = None
        j = w.latest_jpeg()
        if j:
            try:
                img_rel = "%s/%s_%s_bewegung.jpg" % (day, stamp, w.id)
                p = os.path.join(self.snap_dir, img_rel)
                os.makedirs(os.path.dirname(p), exist_ok=True)
                with open(p, "wb") as f:
                    f.write(j[2])
            except Exception as e:
                self.log("Ereignisbild: %s" % e)
                img_rel = None
        b = box or (None, None, None, None)
        eid = self.store.x(
            "INSERT INTO events(ts, ts_end, stream_id, stream_name, kind, label, area, x1, y1, x2, y2, img) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
            (now, now, w.id, w.cfg.get("name", w.id), "motion", "Bewegung", area, b[0], b[1], b[2], b[3], img_rel))
        if (sc.get("record") or "off") == "motion":
            self._start_recording(w, eid, now, sc)
        if self.cfg.get("mqtt").get("enabled"):
            self._mqtt_async("motion", dict(event=eid, stream=w.id, stream_name=w.cfg.get("name", w.id),
                                            area=round(area, 2), ts=now,
                                            time=time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now)),
                                            img="/files/" + img_rel if img_rel else None))
        return eid

    def _start_recording(self, w, eid, now, sc):
        if self.recorder.busy(w.id):
            return False
        day = time.strftime("%Y-%m-%d", time.localtime(now))
        rel = "%s/%s_%s.mp4" % (day, time.strftime("%H%M%S", time.localtime(now)), w.id)
        codec = (w.probed[0] if getattr(w, "probed", None) else None) or ""
        if not self._space_ok():
            return False
        ok = self.recorder.start(self._conn_cfg(sc), codec, getattr(w, "proto", "tcp"), os.path.join(self.media.clip_dir, rel), rel,
                                 eid, self._recording_done, t_event=now)
        if ok:
            self.store.x("UPDATE events SET rec=1 WHERE id=?", (eid,))
        return ok

    def _sync_rings(self):
        """Vorlauf-Ringpuffer fuer Streams mit Aufnahme + Vorlauf starten bzw. beenden."""
        want = set()
        with self.lock:
            ws = list(self.workers.values())
        for w in ws:
            sc = self.stream_cfg(w.id)
            if not sc or (sc.get("record") or "off") == "off" or float(sc.get("record_pre_s", 0) or 0) <= 0:
                continue
            if stream_mode(sc) == "off":
                continue                    # ohne Bewegungserkennung gibt es keine Ausloeser
            want.add(w.id)
            if w.status != "live":
                continue
            codec = (w.probed[0] if getattr(w, "probed", None) else None) or ""
            try:
                self.recorder.ensure_ring(self._conn_cfg(sc), codec, getattr(w, "proto", "tcp"))
            except Exception as e:
                self.log("Vorlauf-Puffer: %s" % e)
        for sid in self.recorder.ring_ids():
            if sid not in want:
                self.recorder.stop_ring(sid)

    # ------------------------------------------------------------------
    # Speicherplatz
    # ------------------------------------------------------------------
    def _space_ok(self):
        st = self.cfg.get("storage")
        free, _ = self._free()
        if free is None:
            return True
        if st.get("loop"):
            if free < self._reserve():
                self.loop_cleanup()
            return True
        if free < 200 * 1048576:
            if time.time() - getattr(self, "_full_warn", 0) > 600:
                self._full_warn = time.time()
                self.log("Speicher voll (%d MB frei) - keine Aufnahme. Tipp: Loop-Betrieb einschalten "
                         "oder alte Ereignisse löschen." % (free // 1048576))
            return False
        return True

    def _free(self):
        try:
            v = os.statvfs(self.media.root)
            return v.f_bavail * v.f_frsize, v.f_blocks * v.f_frsize
        except OSError:
            return None, None

    def _reserve(self):
        st = self.cfg.get("storage")
        free, total = self._free()
        gb = float(st.get("loop_reserve_gb", 2) or 0)
        pct = float(st.get("loop_reserve_pct", 5) or 0)
        return max(gb * 1073741824, (total or 0) * pct / 100.0, 300 * 1048576)

    def loop_cleanup(self):
        """Loop-Betrieb: Speicher bis auf die Reserve fuellen, dann die aeltesten Ereignisse loeschen."""
        st = self.cfg.get("storage")
        if not st.get("loop") or self.media.state == "ersatz":
            return 0
        root = os.path.realpath(self.media.root) + os.sep

        def here(r):
            for kind, rel in (("clips", r["clip"]), ("snaps", r["img"])):
                if rel:
                    p = self.media.find(kind, rel)
                    if p and os.path.exists(p) and os.path.realpath(p).startswith(root):
                        return True
            return False

        with self.clean_lock:
            removed = 0
            reserve = self._reserve()
            after = -1.0
            for _ in range(500):
                free, _t = self._free()
                if free is None or free >= reserve:
                    break
                batch = []
                while not batch:
                    rows = self.store.q("SELECT id, ts, img, clip FROM events WHERE rec=0 AND ts>? ORDER BY ts LIMIT 100",
                                        (after,))
                    if not rows:
                        break
                    after = rows[-1]["ts"]
                    batch = [r for r in rows if here(r)][:20]
                if not batch:
                    if time.time() - getattr(self, "_loop_warn", 0) > 3600:
                        self._loop_warn = time.time()
                        self.log("Loop: Speicher unter der Reserve, aber keine eigenen Dateien mehr zum Löschen")
                    break
                after = batch[-1]["ts"]
                self.delete_events([r["id"] for r in batch])
                removed += len(batch)
            if removed and time.time() - getattr(self, "_loop_log", 0) > 600:
                self._loop_log = time.time()
                self.log("Loop: %d älteste Ereignisse überschrieben (Reserve %.1f GB)" % (removed, reserve / 1073741824.0))
            return removed

    def rescan_media(self, force=False):
        """Bilder/Videos auf den Speicherorten, die nicht (mehr) in der Datenbank stehen, wieder aufnehmen."""
        if getattr(self, "_rescanning", False):
            return 0
        self._rescanning = True
        try:
            time.sleep(1.0)
            known = set()
            for r in self.store.q("SELECT img, clip FROM events"):
                known.update(x for x in (r["img"], r["clip"]) if x)
            names = {sc["id"]: sc.get("name", sc["id"]) for sc in self.cfg.get("streams")}
            found = {}
            for root in self.media.roots():
                for kind in ("snaps", "clips"):
                    base = os.path.join(root, kind)
                    for dp, _, files in os.walk(base):
                        for fn in files:
                            if fn.endswith(".part"):
                                continue
                            rel = os.path.relpath(os.path.join(dp, fn), base).replace(os.sep, "/")
                            if rel not in known and rel not in found:
                                found[rel] = kind

            def ts_of(day, stamp):
                try:
                    hms, ms = (stamp.split("_") + ["0"])[:2]
                    return time.mktime(time.strptime(day + " " + hms, "%Y-%m-%d %H%M%S")) + int(ms) / 1000.0
                except Exception:
                    return None
            n = 0
            for rel, kind in sorted(found.items()):
                if "/" not in rel:
                    continue
                day, fn = rel.split("/", 1)
                stem, ext = os.path.splitext(fn)
                if kind == "clips" and ext == ".mp4":
                    parts = stem.split("_", 1)
                    ts = ts_of(day, parts[0])
                    if ts is None or len(parts) < 2:
                        continue
                    sid = parts[1]
                    p = self.media.find("clips", rel)
                    dur = _clip_duration(p)
                    self.store.x("INSERT INTO events(ts, ts_end, stream_id, stream_name, kind, label, area, clip, "
                                 "clip_dur, clip_size, rec) VALUES(?,?,?,?,?,?,?,?,?,?,0)",
                                 (ts, ts + (dur or 0), sid, names.get(sid, sid), "motion", "Video (wiederhergestellt)",
                                  0, rel, dur, os.path.getsize(p) if p and os.path.exists(p) else None))
                    n += 1
                elif kind == "snaps" and stem.endswith("_bewegung"):
                    bits = stem.split("_")
                    ts = ts_of(day, "_".join(bits[:2]))
                    if ts is None or len(bits) < 4:
                        continue
                    sid = "_".join(bits[2:-1])
                    self.store.x("INSERT INTO events(ts, ts_end, stream_id, stream_name, kind, label, area, img, rec) "
                                 "VALUES(?,?,?,?,?,?,?,?,0)", (ts, ts, sid, names.get(sid, sid), "motion", "Bewegung", 0, rel))
                    n += 1
            if n:
                self.log("Bestand eingelesen: %d Ereignisse/Videos wieder aufgenommen" % n)
            return n
        except Exception as e:
            self.log("Bestand einlesen: %s" % e)
            return 0
        finally:
            self._rescanning = False

    # ------------------------------------------------------------------
    # Status je Stream und Speicherfuellstand (UI + MQTT)
    # ------------------------------------------------------------------
    def stream_states(self):
        now = time.time()
        out = []
        for sc in self.cfg.get("streams"):
            sid = sc["id"]
            w = self.workers.get(sid)
            mode = stream_mode(sc) if sc.get("enabled", True) else "aus"
            online = bool(w and w.status == "live" and w.last_ts and now - w.last_ts < 10)
            a = self.area.get(sid)
            area = round(a[1], 1) if (a and now - a[0] < 5 and online and mode == "motion") else None
            moving = area is not None and area >= float(sc.get("motion_pct", 0.5) or 0.5)
            ring = self.recorder.ring_info(sid)
            lm = self.last_motion_ts.get(sid)
            out.append(dict(
                id=sid, name=sc.get("name", sid), key=topic_name(sc.get("name", sid)),
                erreichbar=1 if online else 0,
                status=(w.status if w else ("deaktiviert" if not sc.get("enabled", True) else "pausiert")),
                bilder_s=round(w.fps, 1) if w and online else 0,
                analyse={"motion": "bewegung", "off": "aus"}.get(mode, mode),
                bewegung=1 if moving else 0,
                bewegung_flaeche=area if area is not None else 0,
                aufnahme=1 if self.recorder.busy(sid) else 0,
                aufnahme_modus={"off": "aus", "motion": "bewegung"}.get(sc.get("record") or "off", "aus"),
                vorlauf_puffer=(1 if ring and ring.get("ok") else 0) if ring is not None else 0,
                letzte_bewegung=time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(lm)) if lm else "",
                fehler=mask_url((w.error if w and not online else "") or "")))
        return out

    def _status_loop(self):
        last_space = 0.0
        backoff = 0.0
        while not self.stop_ev.wait(1.0):
            try:
                m = self.cfg.get("mqtt")
                if not m.get("enabled") or time.time() < backoff:
                    if not m.get("enabled"):
                        self.mq_sent = {}
                    continue
                fail = []

                def pub(topic, val):
                    if fail:
                        return False
                    if self.mqtt.publish(m, topic, val):
                        return True
                    fail.append(topic)
                    return False
                pre = (m.get("prefix") or "sentinel2").strip("/")
                now = time.time()
                full = now - self.mq_full > 60
                if m.get("publish_streams", True):
                    for st in self.stream_states():
                        base = "%s/stream/%s" % (pre, st["key"])
                        vals = {k: v for k, v in st.items() if k not in ("id", "key")}
                        changed = False
                        for k, v in vals.items():
                            topic = base + "/" + k
                            sv = str(v)
                            if full or self.mq_sent.get(topic) != sv:
                                if pub(topic, sv):
                                    self.mq_sent[topic] = sv
                                    changed = True
                        if changed:
                            pub(base + "/json", json.dumps(vals, ensure_ascii=False))
                if m.get("publish_storage", True) and \
                        now - last_space >= float(m.get("storage_interval_s", 5) or 5) - 0.05:
                    last_space = now
                    locs, _ = self.space.get()
                    for l in locs:
                        base = "%s/speicher/%s" % (pre, l["key"])
                        gb = lambda v: round(v / 1073741824.0, 2) if v is not None else ""
                        vals = dict(name=l["name"], erreichbar=1 if l["reachable"] else 0, aktiv=1 if l["active"] else 0,
                                    frei_gb=gb(l["free"]), belegt_gb=gb(l["used"]), gesamt_gb=gb(l["total"]),
                                    belegt_prozent=l["pct"] if l["pct"] is not None else "",
                                    frei_prozent=round(100 - l["pct"], 1) if l["pct"] is not None else "",
                                    pfad=l["path"])
                        for k, v in vals.items():
                            pub(base + "/" + k, str(v))
                        pub(base + "/json", json.dumps(vals, ensure_ascii=False))
                if fail:
                    self.mq_sent = {}
                    backoff = time.time() + 15
                elif full:
                    self.mq_full = now
            except Exception as e:
                if time.time() - getattr(self, "_mq_err", 0) > 300:
                    self._mq_err = time.time()
                    self.log("MQTT-Status: %s" % e)

    # ------------------------------------------------------------------
    # Ereignisse
    # ------------------------------------------------------------------
    def _recording_done(self, eid, rel, dur, size):
        self.store.x("UPDATE events SET rec=0, clip=?, clip_dur=?, clip_size=? WHERE id=?",
                     (rel, round(dur, 1) if rel else None, size or None, eid))
        if rel and self.cfg.get("mqtt").get("enabled"):
            self._mqtt_async("clip", dict(event=eid, clip="/clips/" + rel, duration=round(dur, 1)))

    def delete_events(self, ids):
        """Ereignisse samt Bild und Video loeschen (ids=None: alle)."""
        if ids is None:
            rows = self.store.q("SELECT * FROM events")
        else:
            ids = [int(i) for i in ids]
            if not ids:
                return 0
            rows = self.store.q("SELECT * FROM events WHERE id IN (%s)" % ",".join(str(i) for i in ids))
        n = 0
        for r in rows:
            if r["rec"]:
                continue                      # Aufnahme laeuft noch
            if r["clip"]:
                self.media.remove("clips", r["clip"])
            if r["img"] and not self.store.q("SELECT 1 FROM alarm_events WHERE img=? LIMIT 1", (r["img"],), one=True):
                self.media.remove("snaps", r["img"])
            self.store.x("DELETE FROM events WHERE id=?", (r["id"],))
            n += 1
        return n

    def events(self, q):
        sql = "SELECT * FROM events WHERE 1=1"
        args = []
        if q.get("stream"):
            sql += " AND stream_id=?"
            args.append(q["stream"])
        if q.get("clip") == "1":
            sql += " AND (clip IS NOT NULL OR rec=1)"
        if q.get("min_area"):
            sql += " AND area>=?"
            args.append(float(q["min_area"]))
        if q.get("before"):
            sql += " AND ts<?"
            args.append(float(q["before"]))
        if q.get("from"):
            sql += " AND ts>=?"
            args.append(float(q["from"]))
        if q.get("to"):
            sql += " AND ts<=?"
            args.append(float(q["to"]))
        sql += " ORDER BY ts DESC LIMIT ?"
        args.append(min(500, int(q.get("limit") or 120)))
        return self.store.q(sql, tuple(args))

    def event_stats(self):
        since = time.time() - 86400
        rows = self.store.q("SELECT stream_name, COUNT(*) n FROM events WHERE ts>=? GROUP BY stream_name", (since,))
        tot = self.store.q("SELECT COUNT(*) n, SUM(CASE WHEN clip IS NOT NULL THEN 1 ELSE 0 END) c FROM events",
                           one=True)
        return dict(last24={r["stream_name"]: r["n"] for r in rows}, events=tot["n"] or 0, clips=tot["c"] or 0,
                    disk_mb=round(self.media.usage() / 1048576.0, 1))

    # ------------------------------------------------------------------
    # Alarme
    # ------------------------------------------------------------------
    def _check_alarms(self, eid, now):
        ev = self.store.q("SELECT * FROM events WHERE id=?", (eid,), one=True)
        if not ev:
            return
        for rule in self.store.q("SELECT * FROM alarms WHERE enabled=1"):
            try:
                if (rule["id"], eid) in self.fired:
                    continue
                if rule["stream"] and rule["stream"] != ev["stream_id"]:
                    continue
                min_area = float(rule["min_area"] or 0)
                if (ev["area"] or 0) < min_area or not in_time_window(rule, now):
                    continue
                since = now - float(rule["window_min"] or 10) * 60
                sql = "SELECT stream_name FROM events WHERE kind='motion' AND ts>=? AND area>=?"
                args = [since, min_area]
                if rule["stream"]:
                    sql += " AND stream_id=?"
                    args.append(rule["stream"])
                rows = self.store.q(sql, args)
                cnt = len(rows)
                streams = sorted({r["stream_name"] for r in rows if r["stream_name"]})
                if cnt < int(rule["min_count"] or 1) or len(streams) < int(rule["min_streams"] or 1):
                    continue
                last = self.cooldown.get(rule["id"])
                if last is None:
                    r = self.store.q("SELECT ts FROM alarm_events WHERE alarm_id=? ORDER BY ts DESC LIMIT 1",
                                     (rule["id"],), one=True)
                    last = r["ts"] if r else 0
                if now - last < float(rule["cooldown_min"] or 0) * 60:
                    continue
                self.cooldown[rule["id"]] = now
                self.fired.append((rule["id"], eid))
                self._fire(rule, ev, cnt, streams, now)
            except Exception as e:
                self.log("Alarmregel %s: %s" % (rule.get("name"), e))

    def _fire(self, rule, ev, cnt, streams, now):
        if int(rule["min_count"] or 1) > 1:
            text = "%s: %d× Bewegung in %s" % (rule["name"], cnt, fmt_dur(rule["window_min"]))
        else:
            text = "%s: Bewegung (%.1f %% der Bildfläche)" % (rule["name"], ev["area"] or 0)
        text += " – " + (", ".join(streams) if streams else ev["stream_name"])
        aid = self.store.x("INSERT INTO alarm_events(ts, alarm_id, alarm_name, stream_id, stream_name, event_id, count, "
                           "streams, img, text) VALUES(?,?,?,?,?,?,?,?,?,?)",
                           (now, rule["id"], rule["name"], ev["stream_id"], ev["stream_name"], ev["id"], cnt,
                            ", ".join(streams), ev["img"], text))
        self.alarm_seq += 1
        self.log("ALARM: " + text)
        payload = dict(id=aid, ts=now, time=time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now)),
                       alarm=rule["name"], stream=ev["stream_id"], stream_name=ev["stream_name"], count=cnt,
                       streams=streams, area=round(ev["area"] or 0, 2), event=ev["id"], text=text,
                       img="/files/" + ev["img"] if ev["img"] else None)
        if rule.get("mqtt") and self.cfg.get("mqtt").get("enabled"):
            self._mqtt_async("alarm", payload)
        hook = (rule.get("webhook") or "").strip()
        if hook:
            threading.Thread(target=self._webhook, args=(hook, payload), daemon=True).start()

    def _webhook(self, url, payload):
        try:
            req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"),
                                         headers={"Content-Type": "application/json"})
            urllib.request.urlopen(req, timeout=10).read()
        except Exception as e:
            self.log("Webhook fehlgeschlagen: %s" % e)

    def _mqtt_async(self, sub, payload):
        m = self.cfg.get("mqtt")
        topic = "%s/%s" % ((m.get("prefix") or "sentinel2").strip("/"), sub)

        def go():
            if not self.mqtt.publish(m, topic, json.dumps(payload, ensure_ascii=False)):
                self.log("MQTT: %s" % self.mqtt.last_error)

        threading.Thread(target=go, daemon=True).start()

    def test_alarm(self, rule_id):
        rule = self.store.q("SELECT * FROM alarms WHERE id=?", (rule_id,), one=True)
        if not rule:
            return False
        now = time.time()
        payload = dict(test=True, alarm=rule["name"], text="Testalarm „%s“" % rule["name"],
                       time=time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now)))
        if rule.get("mqtt") and self.cfg.get("mqtt").get("enabled"):
            self._mqtt_async("alarm", payload)
        if (rule.get("webhook") or "").strip():
            threading.Thread(target=self._webhook, args=(rule["webhook"].strip(), payload), daemon=True).start()
        self.store.x("INSERT INTO alarm_events(ts, alarm_id, alarm_name, stream_name, count, streams, text) "
                     "VALUES(?,?,?,?,?,?,?)", (now, rule["id"], rule["name"], "Test", 0, "", payload["text"]))
        self.alarm_seq += 1
        return True

    # ------------------------------------------------------------------
    # Haushalt: Aufbewahrung, Speicherplatz, Stream-Waechter, Updates
    # ------------------------------------------------------------------
    def _housekeeping(self):
        last_clean = 0
        last_loop = 0
        last_upd = time.time() - 6 * 3600 + 120   # erste Update-Pruefung 2 min nach dem Start
        confirmed = False
        while not self.stop_ev.wait(10):
            try:
                now = time.time()
                if self.updater is not None:
                    if not confirmed and now - self.started > 60:
                        confirmed = True
                        self.updater.confirm_running()
                    if self.cfg.get("update").get("auto_check", True) and now - last_upd > 6 * 3600:
                        last_upd = now
                        threading.Thread(target=self.updater.check, daemon=True).start()
                with self.lock:
                    ws = list(self.workers.values())
                for w in ws:
                    if w.status == "live" and w.last_ts and now - w.last_ts > 30:
                        self.log("Stream %s liefert keine Bilder mehr - Neustart" % w.cfg.get("name"))
                        w._kill()
                for sid in list(self.live):
                    if sid not in self.workers:
                        self.live.pop(sid, None)
                self.media.check()
                self._sync_rings()
                if now - last_loop > 30:
                    last_loop = now
                    self.loop_cleanup()
                if self.cfg.get("mqtt").get("enabled"):
                    self.mqtt.ping()
                if now - last_clean > 3600:
                    last_clean = now
                    self.cleanup()
            except Exception as e:
                self.log("Wartung: %s" % e)

    def cleanup(self):
        st = self.cfg.get("storage")
        if self.media.state == "ersatz":
            return 0        # Speicherort fehlt gerade: Bestand nicht anfassen
        removed = 0
        days = float(st.get("max_days", 30) or 0)
        if days > 0:
            old = [r["id"] for r in self.store.q("SELECT id FROM events WHERE ts<?", (time.time() - days * 86400,))]
            if old:
                removed += self.delete_events(old)
        cap = float(st.get("max_mb", 8000) or 0) * 1048576
        if st.get("loop"):
            cap = 0
            self.loop_cleanup()
        if cap > 0:
            used = self.media.usage()
            while used > cap:
                rows = self.store.q("SELECT id FROM events WHERE rec=0 ORDER BY ts LIMIT 20")
                if not rows:
                    break
                removed += self.delete_events([r["id"] for r in rows])
                used = self.media.usage()
        for root in self.media.roots():
            for kind in ("snaps", "clips"):
                base = os.path.join(root, kind)
                for d in (os.listdir(base) if os.path.isdir(base) else []):
                    p = os.path.join(base, d)
                    if os.path.isdir(p) and not os.listdir(p) and d != time.strftime("%Y-%m-%d"):
                        try:
                            os.rmdir(p)
                        except OSError:
                            pass
        self.store.x("DELETE FROM alarm_events WHERE ts<?", (time.time() - 90 * 86400,))
        if removed:
            self.log("Aufräumen: %d alte Ereignisse entfernt" % removed)
        return removed

    def purge(self, alarms=False):
        n = self.delete_events(None)
        if alarms:
            self.store.x("DELETE FROM alarm_events")
        self.log("Alles gelöscht: %d Ereignisse%s" % (n, " und Alarmverlauf" if alarms else ""))
        return n

    # ------------------------------------------------------------------
    def status(self):
        with self.lock:
            ws = [w.info() for w in self.workers.values()]
        now = time.time()
        for x in ws:
            sc = self.stream_cfg(x["id"])
            x["recording"] = self.recorder.busy(x["id"])
            x["prebuf"] = self.recorder.ring_info(x["id"])
            x["analysis"] = stream_mode(sc)
            a = self.area.get(x["id"])
            x["area"] = round(a[1], 2) if a and now - a[0] < 5 else None
            x["motion"] = bool(x["area"] is not None and x["area"] >= float(sc.get("motion_pct", 0.5) or 0.5))
        mm = list(self.mot_ms)
        load = None
        try:
            load = open("/proc/loadavg").read().split()[:3]
        except Exception:
            pass
        unack = self.store.q("SELECT COUNT(*) n FROM alarm_events WHERE ack=0", one=True)["n"]
        return dict(version=self.version, streams=ws, platform=sysinfo.platform_name(), cpu=sysinfo.cpu_name(),
                    openwrt=sysinfo.is_openwrt(), decoder=decoder_info(), sys=sysinfo.system_stats(),
                    update=self.updater.public() if self.updater else None,
                    motion_ms=round(sum(mm) / len(mm), 1) if mm else None, numpy=np.__version__,
                    opencv=bool(cv2 is not None), ffmpeg=bool(find_ffmpeg()),
                    error=self.engine_error, load=load, unack=unack, alarm_seq=self.alarm_seq,
                    uptime=int(now - self.started), time=now, time_text=time.strftime("%d.%m.%Y %H:%M:%S"))

    def power(self, action):
        """Geraet herunterfahren bzw. neu starten - vorher Aufnahmen sauber abschliessen."""
        time.sleep(1.0)
        try:
            self.recorder.stop_all()
        except Exception:
            pass
        try:
            self.store.x("PRAGMA wal_checkpoint(TRUNCATE)")
        except Exception:
            pass
        subprocess.call(["sync"])
        cmds = ([["systemctl", "poweroff"], ["poweroff"], ["shutdown", "-h", "now"]] if action == "shutdown"
                else [["systemctl", "reboot"], ["reboot"], ["shutdown", "-r", "now"]])
        for c in cmds:
            try:
                if subprocess.call(c, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) == 0:
                    return
            except OSError:
                continue
        self.log("%s nicht möglich (fehlende Rechte?)" % ("Herunterfahren" if action == "shutdown" else "Neustart"))

    def shutdown(self):
        self.stop_ev.set()
        try:
            self.recorder.stop_all()
        except Exception:
            pass
        for w in list(self.workers.values()):
            w.stop()
        self.store.close()
