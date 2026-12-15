"""Konfiguration (config.json neben app.py, gut lesbares JSON)."""
import copy
import json
import os
import re
import threading
from urllib.parse import quote, unquote

CONFIG_VERSION = 1

# Standardwerte je Stream (fehlende Schluessel werden beim Laden ergaenzt)
STREAM_DEFAULTS = {
    "enabled": True,
    "user": "",                  # Benutzername der Kamera (wird beim Verbinden in die URL eingesetzt)
    "password": "",              # Kennwort der Kamera (Sonderzeichen werden automatisch kodiert)
    "analysis": "motion",        # motion = Bewegungserkennung | off = nur Live-Bild
    "motion_pct": 0.5,           # ab so viel % bewegter Bildflaeche gilt es als Bewegung
    "motion_level": 18,          # Grauwert-Unterschied zum Hintergrund, ab dem ein Pixel als bewegt gilt
    "motion_frames": 2,          # so viele Bilder in Folge, bis ein Ereignis entsteht
    "motion_quiet_s": 8,         # Ereignis endet nach so vielen Sekunden ohne Bewegung
    "motion_cooldown_s": 10,     # Mindestabstand zwischen zwei Ereignissen
    "mask": "",                  # ausgeblendete Bereiche (Raster 32x18, Hex)
    "record": "off",             # off | motion
    "record_s": 15,
    "record_pre_s": 5,
    "record_extend": True,
    "record_max_s": 60,
    "fps": 3,
    "width": 640,
    "keyframes_only": False,
    "transport": "auto",
    "hwaccel": False,
}

DEFAULTS = {
    "config_version": CONFIG_VERSION,
    "server": {"host": "0.0.0.0", "port": 8098},
    "streams": [],
    "motion": {
        "interval_s": 0.3,       # Mindestabstand zwischen zwei Auswertungen je Stream
        "learn_rate": 0.08,      # wie schnell sich das Hintergrundbild anpasst
        "denoise": True,         # einzelne bewegte Pixel (Rauschen) ignorieren
        "show_cells": True,      # bewegte Bereiche im Live-Bild einzeln umrahmen
    },
    # target: Speicherort fuer Bilder/Videos (local | path | disk | nas), siehe storage.py
    "storage": {"max_days": 30, "max_mb": 8000, "target": {"type": "local"}, "old_roots": [],
                "loop": False, "loop_reserve_gb": 2, "loop_reserve_pct": 5},
    "mqtt": {"enabled": False, "host": "127.0.0.1", "port": 1883, "user": "", "password": "",
             "prefix": "sentinel2",
             "publish_streams": True,            # <praefix>/stream/<Name>/<wert>
             "publish_storage": True, "storage_interval_s": 5},
    "ui": {"sound": True},
    "update": {"repo": "Scorch1262/Sentinel-MK2", "branch": "main", "auto_check": True},
}


def _merge(base, over):
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


_CRED_RE = re.compile(r"^([A-Za-z][A-Za-z0-9+.-]*://)(.*)@(\[?[A-Za-z0-9.\-:\]]+(?:[/?#].*)?)$", re.S)


def split_credentials(url):
    """'rtsp://benutzer:kennwort@host/pfad' -> ('rtsp://host/pfad', benutzer, kennwort).

    Auch unkodierte Sonderzeichen im Kennwort (z. B. @ / : #) werden erkannt: Getrennt wird am
    letzten '@' vor dem Host. Bereits %-kodierte Angaben werden dekodiert.
    """
    url = (url or "").strip()
    m = _CRED_RE.match(url)
    if not m:
        return url, None, None
    info, host = m.group(2), m.group(3)
    if "/" in info and not re.search(r"[/?#]", host):
        return url, None, None              # '@' steht erst im Pfad, keine Zugangsdaten
    user, _, pw = info.partition(":")
    if re.search(r"[/?#]", user):
        return url, None, None              # Benutzername mit / ? # -> eher Pfad als Zugangsdaten
    return m.group(1) + m.group(3), unquote(user), unquote(pw)


def full_url(s):
    """Adresse zum Verbinden: Benutzer/Kennwort %-kodiert in die URL einsetzen (ffmpeg dekodiert sie wieder)."""
    url = (s.get("url") or "").strip()
    user, pw = s.get("user") or "", s.get("password") or ""
    if not (user or pw) or "://" not in url:
        return url
    base, _, _ = split_credentials(url)
    scheme, rest = base.split("://", 1)
    cred = quote(user, safe="") + ((":" + quote(pw, safe="")) if pw else "")
    return "%s://%s@%s" % (scheme, cred, rest)


def normalize_stream(s):
    """Stream-Eintrag mit Standardwerten ergaenzen (auch fuer uebernommene MK1-Eintraege)."""
    out = dict(STREAM_DEFAULTS)
    out.update({k: v for k, v in (s or {}).items() if v is not None})
    if out.get("analysis") not in ("motion", "off"):
        out["analysis"] = "motion"          # MK1: "objects" -> hier Bewegung
    if out.get("record") not in ("off", "motion"):
        out["record"] = "motion" if out.get("record") == "objects" else "off"
    for k in ("detect", "decoder"):         # MK1-Reste
        out.pop(k, None)
    # Zugangsdaten aus der URL in eigene Felder uebernehmen (z. B. aus MK1 oder von Hand eingetragen)
    if not out.get("user") and not out.get("password"):
        url, user, pw = split_credentials(out.get("url"))
        if user is not None:
            out.update(url=url, user=user, password=pw)
    return out


class Config:
    def __init__(self, path):
        self.path = path
        self.lock = threading.RLock()
        self.data = copy.deepcopy(DEFAULTS)
        self.load()

    def load(self):
        if os.path.exists(self.path):
            try:
                raw = open(self.path, "rb").read().decode("utf-8-sig")
                loaded = json.loads(raw)
                # Reste aus Sentinel MK1 (KI) entfernen
                for k in ("detection", "identity", "fan"):
                    loaded.pop(k, None)
                self.data = _merge(DEFAULTS, loaded)
            except Exception as e:
                bad = self.path + ".defekt"
                try:
                    os.replace(self.path, bad)
                except Exception:
                    pass
                print("config.json unlesbar (%s) - Standardwerte, alte Datei: %s" % (e, bad))
                self.data = copy.deepcopy(DEFAULTS)
        self.data["streams"] = [normalize_stream(s) for s in self.data.get("streams") or [] if s.get("id")]
        self.data["config_version"] = CONFIG_VERSION
        self.save()

    def save(self):
        with self.lock:
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.data, f, indent=2, ensure_ascii=False)
            os.replace(tmp, self.path)

    def get(self, *keys):
        with self.lock:
            d = self.data
            for k in keys:
                d = d[k]
            return copy.deepcopy(d)

    def update(self, section, values):
        with self.lock:
            if isinstance(self.data.get(section), dict) and isinstance(values, dict):
                self.data[section] = _merge(self.data[section], values)
            else:
                self.data[section] = values
            self.save()
