#!/usr/bin/env python3
"""
Sentinel MK2 - Bewegungserkennung und Videoaufnahme fuer mehrere RTSP-Kameras
=============================================================================

Ohne KI und ohne GPU: erkennt Bewegung in RTSP-Streams per Hintergrundvergleich, umrahmt bewegte
Bereiche, speichert Ereignisse mit Bild und Videoschnipsel (mit Vorlauf), meldet Alarme per
Oberflaeche, MQTT und Webhook.

Start:   python3 app.py [--port 8098] [--host 0.0.0.0]
Updates: Weboberflaeche -> Einstellungen -> Updates (GitHub Scorch1262/Sentinel-MK2)
Daten:   config.json und Ordner data/ neben dieser Datei
Geraete: jedes Linux mit Python 3.6+, numpy und ffmpeg - Intel/AMD oder ARM, z. B. Ubuntu,
         Debian, Raspberry Pi OS oder OpenWrt (GL.iNet Brume 2); install.sh richtet alles ein
"""
import argparse
import os
import signal
import sys
import threading
import time

VERSION = "1.1.0"

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)
# numpy/OpenBLAS: ein Kern reicht fuer die kleinen Bewegungsbilder (bleibt Platz fuer ffmpeg)
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
os.environ.setdefault("OMP_NUM_THREADS", "1")
# mitgelieferte Python-Pakete (z. B. numpy unter OpenWrt, von install.sh in .pylibs abgelegt)
if os.path.isdir(os.path.join(BASE, ".pylibs")):
    sys.path.insert(1, os.path.join(BASE, ".pylibs"))



def update_guard(data_dir):
    """Rueckfall nach einem Update: startet die neue Version zweimal nicht, wird die Sicherung
    zurueckgespielt (nur Standardbibliothek - funktioniert auch, wenn das Paket defekt ist)."""
    import json
    import shutil
    sf = os.path.join(data_dir, "update_state.json")
    try:
        st = json.load(open(sf))
    except Exception:
        return
    if st.get("status") != "pending":
        return
    st["attempts"] = int(st.get("attempts", 0)) + 1
    bdir = st.get("backup") or ""
    if st["attempts"] > 2 and os.path.isdir(bdir):
        print("Update auf v%s startet nicht - stelle v%s wieder her" % (st.get("to_version"), st.get("from_version")),
              flush=True)
        for name in os.listdir(bdir):
            s, t = os.path.join(bdir, name), os.path.join(BASE, name)
            if os.path.isdir(s):
                shutil.rmtree(t, ignore_errors=True)
                shutil.copytree(s, t)
            else:
                shutil.copy2(s, t)
        st["status"] = "rolled_back"
        st["ts"] = time.time()
    json.dump(st, open(sf, "w"))
    if st["status"] == "rolled_back":
        os.execv(sys.executable, [sys.executable] + sys.argv)


def main():
    ap = argparse.ArgumentParser(description="Sentinel MK2")
    ap.add_argument("--port", type=int, default=None, help="Web-Port (Standard aus config.json, sonst 8098)")
    ap.add_argument("--host", default=None, help="Adresse (Standard 0.0.0.0 = alle)")
    ap.add_argument("--data", default=None, help="anderer Ordner fuer config.json und data/")
    args = ap.parse_args()

    base = os.path.abspath(args.data) if args.data else BASE
    os.makedirs(os.path.join(base, "data"), exist_ok=True)
    update_guard(os.path.join(base, "data"))

    try:
        import numpy  # noqa: F401
    except ImportError:
        print("FEHLER: numpy fehlt - install.sh erneut ausführen (Ubuntu/Debian: sudo apt install python3-numpy)")
        sys.exit(1)
    from sentinel.config import Config
    from sentinel.engine import Engine
    from sentinel.updater import Updater
    from sentinel.web import Api, Server, make_handler
    cfg = Config(os.path.join(base, "config.json"))
    srv_cfg = cfg.get("server")
    env_port = os.environ.get("SENTINEL_PORT")
    port = args.port or (int(env_port) if env_port else None) or int(srv_cfg.get("port", 8098))
    host = args.host or srv_cfg.get("host", "0.0.0.0")

    engine = Engine(base, cfg, VERSION)

    def restart():
        time.sleep(0.8)
        engine.log("Neustart angefordert")
        engine.shutdown()
        os.execv(sys.executable, [sys.executable] + sys.argv)

    engine.updater = Updater(BASE, os.path.join(base, "data"), cfg, VERSION, engine.log, restart)
    ctx = dict(port=port, port_locked=bool(args.port or env_port), restart=restart)
    api = Api(engine, ctx)
    try:
        httpd = Server((host, port), make_handler(engine, api))
    except OSError as e:
        print("FEHLER: Port %d ist belegt oder nicht nutzbar (%s)" % (port, e))
        sys.exit(2)
    engine.start()
    engine.log("Weboberflaeche: http://%s:%d/" % ("<geräte-ip>" if host == "0.0.0.0" else host, port))

    def stop(*_):
        engine.log("Beende ...")
        threading.Thread(target=httpd.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    try:
        httpd.serve_forever(poll_interval=0.5)
    finally:
        engine.shutdown()


if __name__ == "__main__":
    main()
