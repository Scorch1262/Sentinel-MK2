"""RTSP-/Videoquellen ueber ffmpeg (laeuft auf jedem Linux-System, keine GPU noetig).

Ein ffmpeg-Prozess je Kamera mit zwei Ausgaben aus derselben Bildfolge:

* MJPEG in der eingestellten Breite - fuer Live-Ansicht und Ereignisbilder
* kleines Graustufenbild (MOTION_W x MOTION_H) als Rohdaten - fuer die Bewegungserkennung

Die Bewegungserkennung bekommt damit nur ca. 37 KB je Bild statt eines vollen Farbbildes -
wichtig auf schwachen Geraeten (z. B. GL.iNet Brume 2 mit OpenWrt).
"""
import collections
import json
import os
import re
import select
import shutil
import subprocess
import threading
import time

import numpy as np

from .imaging import jpeg_size

MOTION_W = 256
MOTION_H = 144


def find_tool(name):
    for c in (shutil.which(name), "/usr/bin/" + name, "/usr/local/bin/" + name):
        if c and os.path.exists(c):
            return c
    return None


def find_ffmpeg():
    return find_tool("ffmpeg")


_FFVER = {}


def ffmpeg_major(ff):
    if ff not in _FFVER:
        v = 0
        try:
            out = subprocess.run([ff, "-version"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                 timeout=10).stdout.decode("utf-8", "replace")
            m = re.search(r"ffmpeg version n?(\d+)\.", out)
            v = int(m.group(1)) if m else 0
        except Exception:
            pass
        _FFVER[ff] = v
    return _FFVER[ff]


def decoder_info():
    ff = find_ffmpeg()
    if not ff:
        return "fehlt"
    v = ffmpeg_major(ff)
    return "ffmpeg %s(CPU)" % (("%d " % v) if v else "")


def mask_url(url):
    return re.sub(r"(://[^:/@]+:)[^@]*@", r"\1***@", url or "")


def probe(url, timeout=25, transport="tcp"):
    """Codec und Aufloesung des ersten Videostroms ermitteln: (codec, breite, hoehe) oder (None, None, None)."""
    fp = find_tool("ffprobe")
    if not fp:
        return None, None, None
    cmd = [fp, "-v", "error"]
    if url.lower().startswith("rtsp"):
        cmd += ["-rtsp_transport", transport or "tcp"]
    cmd += ["-select_streams", "v:0", "-show_entries", "stream=codec_name,width,height", "-of", "json", url]
    try:
        out = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout).stdout
        st = json.loads(out.decode("utf-8", "replace") or "{}").get("streams") or []
        if st and st[0].get("width"):
            return st[0].get("codec_name"), int(st[0]["width"]), int(st[0]["height"])
    except Exception:
        pass
    return None, None, None


class StreamWorker(threading.Thread):
    def __init__(self, cfg, log):
        super().__init__(daemon=True)
        self.cfg = dict(cfg)
        self.id = cfg["id"]
        self.log = log
        self.stop_ev = threading.Event()
        self.lock = threading.Lock()
        self.cond = threading.Condition(self.lock)
        self.proc = None
        self.status = "startet"
        self.error = ""
        self.size = None              # (breite, hoehe) des JPEG-Bildes
        self.jpeg = None              # (idx, ts, bytes)
        self.jpegs = collections.OrderedDict()   # idx -> bytes (kleiner Puffer)
        self.gray = None              # (idx, ts, ndarray uint8 MOTION_H x MOTION_W)
        self.last_ts = 0.0
        self.fps = 0.0
        self.started = 0.0
        self._fps_t = time.time()
        self._fps_n = 0
        self.restarts = 0
        self.probed = None
        tr = (cfg.get("transport") or "auto").lower()
        self.auto_tr = tr not in ("tcp", "udp")
        self.proto = "tcp" if self.auto_tr else tr
        self.fail_tr = 0
        self.fail_hw = 0

    # ------------------------------------------------------------------
    def stop(self):
        self.stop_ev.set()
        self._kill()
        with self.cond:
            self.cond.notify_all()

    def _kill(self):
        p = self.proc
        if p and p.poll() is None:
            try:
                p.terminate()
                p.wait(timeout=3)
            except Exception:
                try:
                    p.kill()
                except Exception:
                    pass

    def _probe(self):
        if self.probed is None or not self.probed[0]:
            url = self.cfg.get("url", "").strip()
            self.status = "prüfe Stream"
            self.probed = probe(url, transport=self.proto)
            if not self.probed[0] and self.auto_tr and url.lower().startswith("rtsp"):
                other = "udp" if self.proto == "tcp" else "tcp"
                res = probe(url, transport=other)
                if res[0]:
                    self.log("Stream %s: antwortet nur per %s - nutze %s"
                             % (self.cfg.get("name", self.id), other.upper(), other.upper()))
                    self.proto, self.probed = other, res
            if self.probed[0]:
                self.log("Stream %s: %s %dx%d" % (self.cfg.get("name", self.id), self.probed[0], self.probed[1],
                                                     self.probed[2]))
            elif not getattr(self, "_probe_logged", False):
                self._probe_logged = True
                self.log("Stream %s: Codec/Größe nicht ermittelbar (ffprobe) - versuche trotzdem zu verbinden"
                         % self.cfg.get("name", self.id))
        return self.probed

    def _out_size(self, w, h):
        width = int(self.cfg.get("width", 640) or 640)
        width = max(160, min(1920, width - width % 2))
        if not w or not h:
            return width, int(round(width * 9 / 16.0)) // 2 * 2
        width = min(width, w - w % 2)
        height = max(2, int(round(width * h / float(w))) // 2 * 2)
        return width, height

    def _fps(self):
        return max(0.2, min(15.0, float(self.cfg.get("fps", 3) or 3)))

    def _ffmpeg_cmd(self, ff, wfd):
        c = self.cfg
        url = c.get("url", "").strip()
        scale = "%d:-2" % self._out_size(None, None)[0]
        pr = self.probed if (self.probed and self.probed[1]) else None
        if pr:
            ow, oh = self._out_size(pr[1], pr[2])
            scale = "%d:%d" % (ow, oh)
            self.size = (ow, oh)
        cmd = [ff, "-hide_banner", "-loglevel", "error", "-nostdin"]
        if c.get("hwaccel") and self.fail_hw < 2:
            cmd += ["-hwaccel", "auto"]
        if c.get("keyframes_only"):
            cmd += ["-skip_frame", "nokey"]
        is_file = "://" not in url
        if url.lower().startswith("rtsp"):
            cmd += ["-rtsp_transport", self.proto]
            v = ffmpeg_major(ff)
            if 0 < v < 5:
                cmd += ["-stimeout", "10000000"]       # ffmpeg 4.x
            elif v >= 5:
                cmd += ["-timeout", "10000000"]
        if is_file:
            cmd += ["-re", "-stream_loop", "-1"]
        q = int(c.get("jpeg_q", 5) or 5)
        cmd += ["-fflags", "nobuffer+discardcorrupt", "-i", url, "-an", "-sn", "-dn",
                "-filter_complex",
                "[0:v]fps=%g,split=2[v0][v1];[v0]scale=%s,format=yuvj420p[a];"
                "[v1]scale=%d:%d:flags=area,format=gray[b]" % (self._fps(), scale, MOTION_W, MOTION_H),
                "-map", "[a]", "-f", "image2pipe", "-flush_packets", "1", "-c:v", "mjpeg", "-q:v", str(q), "pipe:1",
                "-map", "[b]", "-f", "rawvideo", "-pix_fmt", "gray", "pipe:%d" % wfd]
        return cmd

    # ---------------------------------------------------------------- Hauptschleife
    def run(self):
        backoff = 2
        while not self.stop_ev.is_set():
            if not self.cfg.get("url"):
                self.status, self.error = "fehler", "keine URL eingetragen"
                self.stop_ev.wait(10)
                continue
            ff = find_ffmpeg()
            if not ff:
                self.status, self.error = "fehler", "ffmpeg nicht gefunden"
                self.stop_ev.wait(15)
                continue
            r, w = os.pipe()
            try:
                self.status, self.error = "verbinde", ""
                self.size = None
                self._probe()
                cmd = self._ffmpeg_cmd(ff, w)
                self.proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                             stdin=subprocess.DEVNULL, pass_fds=(w,), bufsize=0)
            except Exception as e:
                os.close(r)
                os.close(w)
                self.status, self.error = "fehler", "Start: %s" % e
                self.log("Stream %s: Start fehlgeschlagen: %s" % (self.cfg.get("name", self.id), e))
                backoff = min(60, backoff * 2)
                self.stop_ev.wait(backoff)
                continue
            os.close(w)
            self.started = time.time()
            self.last_ts = 0.0
            errbuf = collections.deque(maxlen=8)
            threading.Thread(target=self._watch_start, args=(self.proc, errbuf), daemon=True).start()
            threading.Thread(target=self._read_err, args=(self.proc.stderr, errbuf), daemon=True).start()
            t_raw = threading.Thread(target=self._read_gray, args=(r,), daemon=True)
            t_raw.start()
            got = self._read_jpeg(self.proc.stdout)
            self._kill()
            t_raw.join(timeout=3)
            if self.stop_ev.is_set():
                break
            lines = list(errbuf)
            errs = [l for l in lines if "rror" in l or "keine Bilder" in l]
            msg = " | ".join((errs or lines)[-3:]) or "Verbindung beendet"
            low = msg.lower()
            if self.proto == "tcp" and not self.auto_tr and ("protocol not supported" in low or "461" in low):
                msg += " - Tipp: Kamera kann kein RTSP über TCP, Transport auf automatisch oder UDP stellen"
            elif "401" in low or "unauthorized" in low:
                msg += " - Tipp: Benutzer/Passwort im Link prüfen"
            elif "404" in low:
                msg += " - Tipp: Pfad hinter dem Port prüfen"
            if self.cfg.get("hwaccel") and not got:
                self.fail_hw += 1
                if self.fail_hw == 2:
                    self.log("Stream %s: Hardware-Beschleunigung liefert keine Bilder - nutze Software-Dekoder"
                             % self.cfg.get("name", self.id))
            if got:
                self.fail_tr = 0
            elif self.auto_tr and self.cfg.get("url", "").lower().startswith("rtsp"):
                self.fail_tr += 1
                if self.fail_tr >= 2:
                    # wie VLC: klappt TCP nicht, mit UDP versuchen (und umgekehrt)
                    self.proto = "udp" if self.proto == "tcp" else "tcp"
                    self.fail_tr = 0
                    self.probed = None
                    self.log("Stream %s: keine Bilder - versuche RTSP über %s"
                             % (self.cfg.get("name", self.id), self.proto.upper()))
            self.status, self.error = "getrennt", mask_url(msg)[-400:]
            self.restarts += 1
            self.log("Stream %s: %s - neuer Versuch" % (self.cfg.get("name", self.id), mask_url(msg)[-160:]))
            backoff = 2 if got else min(60, backoff * 2)
            self.stop_ev.wait(backoff)
        self.status = "gestoppt"

    START_TIMEOUT = 25

    def _watch_start(self, proc, errbuf):
        """Kein erstes Bild nach START_TIMEOUT s -> Prozess beenden (Neuversuch/Transportwechsel greift)."""
        t0 = time.time()
        while not self.stop_ev.is_set() and proc.poll() is None:
            if self.last_ts:
                return
            if time.time() - t0 > self.START_TIMEOUT:
                errbuf.append("keine Bilder nach %d s" % self.START_TIMEOUT)
                try:
                    proc.terminate()
                    proc.wait(timeout=3)
                except Exception:
                    try:
                        proc.kill()
                    except Exception:
                        pass
                return
            time.sleep(0.5)

    def _read_err(self, f, buf):
        for line in iter(f.readline, b""):
            t = line.decode("utf-8", "replace").strip()
            if t:
                buf.append(mask_url(t)[:300])

    def _tick(self, now):
        self.last_ts = now
        self.status = "live"
        self._fps_n += 1
        if now - self._fps_t >= 3:
            self.fps = self._fps_n / (now - self._fps_t)
            self._fps_n, self._fps_t = 0, now

    def _read_jpeg(self, f):
        data = b""
        idx = 0
        got = False
        while not self.stop_ev.is_set():
            chunk = f.read(65536)
            if not chunk:
                break
            data += chunk
            while True:
                s = data.find(b"\xff\xd8")
                if s < 0:
                    data = b""
                    break
                e = data.find(b"\xff\xd9", s + 2)
                if e < 0:
                    if s > 0:
                        data = data[s:]
                    break
                frame = data[s:e + 2]
                data = data[e + 2:]
                if self.size is None:
                    self.size = jpeg_size(frame)
                now = time.time()
                with self.cond:
                    self.jpeg = (idx, now, frame)
                    self.jpegs[idx] = frame
                    while len(self.jpegs) > 12:
                        self.jpegs.popitem(last=False)
                    self.cond.notify_all()
                idx += 1
                got = True
                self._tick(now)
        return got

    def _read_gray(self, fd):
        """Kleine Graustufenbilder fester Groesse lesen (MOTION_W x MOTION_H)."""
        f = os.fdopen(fd, "rb", buffering=0)
        n = MOTION_W * MOTION_H
        idx = 0
        try:
            while not self.stop_ev.is_set():
                buf = bytearray(n)
                mv = memoryview(buf)
                k = 0
                while k < n:
                    rd, _, _ = select.select([f], [], [], 1.0)
                    if not rd:
                        if self.stop_ev.is_set() or self.proc is None or self.proc.poll() is not None:
                            return
                        continue
                    r = f.readinto(mv[k:])
                    if not r:
                        return
                    k += r
                arr = np.frombuffer(bytes(buf), np.uint8).reshape(MOTION_H, MOTION_W)
                with self.lock:
                    self.gray = (idx, time.time(), arr)
                idx += 1
        finally:
            try:
                f.close()
            except Exception:
                pass

    # ------------------------------------------------------------------
    def latest_gray(self):
        with self.lock:
            return self.gray

    def latest_jpeg(self):
        with self.lock:
            return self.jpeg

    def wait_jpeg(self, last_idx, timeout=5.0):
        with self.cond:
            if self.jpeg is None or self.jpeg[0] == last_idx:
                self.cond.wait(timeout)
            return self.jpeg

    def info(self):
        rtsp = self.cfg.get("url", "").lower().startswith("rtsp")
        hw = bool(self.cfg.get("hwaccel")) and self.fail_hw < 2
        return dict(id=self.id, name=self.cfg.get("name", self.id), status=self.status, error=self.error,
                    fps=round(self.fps, 1), size=self.size, restarts=self.restarts,
                    decoder="ffmpeg" + (" (hwaccel)" if hw else ""),
                    codec=(self.probed[0] if self.probed else None) or "",
                    transport=(self.proto.upper() + (" (auto)" if self.auto_tr else "")) if rtsp else "",
                    online=self.status == "live" and time.time() - self.last_ts < 15)
