#!/bin/sh
# ============================================================================
#  Sentinel MK2 – Installer für Linux (Intel/AMD und ARM, ohne GPU)
#
#    Ubuntu / Debian / Raspberry Pi OS  -> /opt/Sentinel-MK2,  Dienst über systemd
#    OpenWrt (z. B. GL.iNet Brume 2)    -> /root/Sentinel-MK2, Dienst über procd
#    Fedora / Arch                      -> /opt/Sentinel-MK2,  Dienst über systemd (Pakete per dnf/pacman)
#
#  Aufruf als root (im entpackten Ordner oder einzeln heruntergeladen):
#     sh install.sh                       installieren bzw. aktualisieren
#     sh install.sh --port 8098           anderen Web-Port verwenden
#     sh install.sh --mit-systemmonitor   System-Monitor-MQTT-MK1 mitinstallieren (--ohne-systemmonitor: nein)
#     sh install.sh --ohne-extras         keine Pakete für USB-Festplatten/Netzwerkspeicher
#     sh install.sh --ohne-firewall       keine Firewall-Regel anlegen
#     sh install.sh uninstall             Dienst entfernen (Programm und Daten bleiben erhalten)
#
#  Ohne entpackten Ordner (lädt alles von GitHub):
#     wget -O /tmp/install.sh https://raw.githubusercontent.com/Scorch1262/Sentinel-MK2/main/install.sh
#     sh /tmp/install.sh
#
#  config.json und data/ (Datenbank, Bilder, Videos) bleiben bei Updates erhalten.
#  Gibt es noch keine config.json, aber ein Sentinel MK1 auf dem Gerät, werden dessen Kameras
#  (Streams) und MQTT-Zugang übernommen.
# ============================================================================
VERSION=1.0.0
REPO=Scorch1262/Sentinel-MK2
SERVICE=sentinel2
PORT=""
FIREWALL=1
EXTRAS=1
SYSMON=ask
ACTION=install

while [ $# -gt 0 ]; do
    case "$1" in
        --port) PORT="$2"; shift ;;
        --port=*) PORT="${1#--port=}" ;;
        --ohne-firewall) FIREWALL=0 ;;
        --ohne-extras) EXTRAS=0 ;;
        --mit-systemmonitor) SYSMON=1 ;;
        --ohne-systemmonitor) SYSMON=0 ;;
        uninstall|--uninstall|deinstallieren) ACTION=uninstall ;;
        -h|--help) sed -n '2,25p' "$0"; exit 0 ;;
    esac
    shift
done

log()  { echo "[Sentinel MK2] $*"; }
fail() { echo "[Sentinel MK2] FEHLER: $*" >&2; exit 1; }

[ "$(id -u)" = "0" ] || fail "bitte als root ausführen (sudo sh install.sh)"

if [ -f /etc/openwrt_release ]; then
    SYS=openwrt
    DIR=${SENTINEL_DIR:-/root/Sentinel-MK2}
else
    SYS=linux
    DIR=${SENTINEL_DIR:-/opt/Sentinel-MK2}
fi
if command -v systemctl >/dev/null 2>&1 && [ -d /run/systemd/system ]; then INIT=systemd
elif [ -f /etc/rc.common ]; then INIT=procd
else INIT=none
fi

# Download mit dem, was da ist: curl -> wget -> Python
fetch() {   # url ziel
    if command -v curl >/dev/null 2>&1; then
        curl -fsSL --retry 3 --connect-timeout 20 -o "$2" "$1" && return 0
    fi
    if command -v wget >/dev/null 2>&1; then
        wget -q -T 30 -O "$2" "$1" && [ -s "$2" ] && return 0
    fi
    command -v python3 >/dev/null 2>&1 || return 1
    python3 - "$1" "$2" <<'PYEOF'
import sys, urllib.request
req = urllib.request.Request(sys.argv[1], headers={"User-Agent": "Sentinel-MK2-Installer"})
with urllib.request.urlopen(req, timeout=60) as r, open(sys.argv[2], "wb") as f:
    while True:
        b = r.read(1 << 16)
        if not b:
            break
        f.write(b)
PYEOF
}

stop_service() {
    if [ $INIT = systemd ]; then systemctl stop $SERVICE >/dev/null 2>&1
    elif [ -x /etc/init.d/$SERVICE ]; then /etc/init.d/$SERVICE stop >/dev/null 2>&1
    fi
}

# ---------------------------------------------------------------------------
if [ "$ACTION" = "uninstall" ]; then
    stop_service
    if [ $INIT = systemd ]; then
        systemctl disable $SERVICE >/dev/null 2>&1
        rm -f /etc/systemd/system/$SERVICE.service
        systemctl daemon-reload
    fi
    if [ -f /etc/init.d/$SERVICE ]; then
        /etc/init.d/$SERVICE disable 2>/dev/null
        rm -f /etc/init.d/$SERVICE
    fi
    if command -v uci >/dev/null 2>&1 && uci -q get firewall.sentinel_mk2 >/dev/null; then
        uci -q delete firewall.sentinel_mk2; uci commit firewall; /etc/init.d/firewall reload >/dev/null 2>&1
    fi
    log "Dienst entfernt. Programm und Daten liegen weiter in $DIR (zum Löschen: rm -rf $DIR)"
    exit 0
fi

log "Installation v$VERSION nach $DIR ($SYS, Dienst: $INIT)"

# ---------------------------------------------------------------------------
# 1) Pakete: Python 3, numpy, SQLite, ffmpeg/ffprobe
# ---------------------------------------------------------------------------
if [ $SYS = openwrt ]; then
    need=""
    for p in python3 python3-pip python3-sqlite3 python3-openssl ffmpeg ffprobe ca-bundle; do
        opkg list-installed 2>/dev/null | grep -q "^$p " || need="$need $p"
    done
    if [ $EXTRAS = 1 ]; then
        for p in lsblk blkid block-mount kmod-usb-storage kmod-fs-ext4 kmod-fs-exfat e2fsprogs \
                 kmod-fs-cifs cifsmount; do
            opkg list-installed 2>/dev/null | grep -q "^$p " || need="$need $p"
        done
    fi
    if [ -n "$need" ]; then
        log "Pakete (opkg):$need"
        n=0
        until opkg update >/dev/null 2>&1; do
            n=$((n+1)); [ $n -ge 4 ] && { log "WARNUNG: opkg update fehlgeschlagen (Internet?)"; break; }
            sleep 8
        done
        for p in $need; do
            opkg install "$p" >/dev/null 2>&1 || log "  WARNUNG: $p nicht installierbar"
        done
    fi
elif command -v apt-get >/dev/null 2>&1; then
    export DEBIAN_FRONTEND=noninteractive
    pk="python3 python3-numpy ffmpeg ca-certificates"
    [ $EXTRAS = 1 ] && pk="$pk util-linux cifs-utils nfs-common exfatprogs ntfs-3g e2fsprogs"
    log "Pakete (apt): $pk"
    apt-get update -q >/dev/null 2>&1 || log "WARNUNG: apt-get update fehlgeschlagen"
    for p in $pk; do
        dpkg -s "$p" >/dev/null 2>&1 && continue
        apt-get install -y -q --no-install-recommends "$p" >/dev/null 2>&1 || log "  WARNUNG: $p nicht installierbar"
    done
    # aeltere Systeme kennen exfatprogs noch nicht
    [ $EXTRAS = 1 ] && ! command -v mkfs.exfat >/dev/null 2>&1 && \
        apt-get install -y -q --no-install-recommends exfat-fuse exfat-utils >/dev/null 2>&1
elif command -v dnf >/dev/null 2>&1; then
    log "Pakete (dnf) ..."
    dnf install -y -q python3 python3-numpy ffmpeg-free cifs-utils nfs-utils exfatprogs >/dev/null 2>&1 \
        || dnf install -y -q python3 python3-numpy ffmpeg >/dev/null 2>&1 || log "WARNUNG: dnf fehlgeschlagen"
elif command -v pacman >/dev/null 2>&1; then
    log "Pakete (pacman) ..."
    pacman -Sy --noconfirm --needed python python-numpy ffmpeg cifs-utils nfs-utils exfatprogs >/dev/null 2>&1 \
        || log "WARNUNG: pacman fehlgeschlagen"
else
    log "Kein bekannter Paketmanager - es wird angenommen, dass python3, numpy und ffmpeg vorhanden sind"
fi
command -v python3 >/dev/null 2>&1 || fail "python3 fehlt"
python3 -c "import sqlite3" 2>/dev/null || fail "Python-Modul sqlite3 fehlt"
command -v ffmpeg >/dev/null 2>&1 || log "WARNUNG: ffmpeg fehlt - ohne ffmpeg können keine Kameras empfangen werden"
command -v ffprobe >/dev/null 2>&1 || log "WARNUNG: ffprobe fehlt - Codec/Auflösung werden nicht vorab erkannt"

# ---------------------------------------------------------------------------
# 2) Programmdateien: entpackter Ordner neben diesem Skript oder GitHub
# ---------------------------------------------------------------------------
SRC=$(cd "$(dirname "$0")" 2>/dev/null && pwd)
TMP=""
if [ ! -f "$SRC/app.py" ] || [ ! -d "$SRC/sentinel" ]; then
    TMP=$(mktemp -d /tmp/sentinel2.XXXXXX)
    log "Lade Programm von GitHub ($REPO) ..."
    ok=0
    for br in main master; do
        if fetch "https://codeload.github.com/$REPO/tar.gz/refs/heads/$br" "$TMP/src.tgz"; then
            mkdir -p "$TMP/x" && tar -xzf "$TMP/src.tgz" -C "$TMP/x" && ok=1 && break
        fi
    done
    [ $ok = 1 ] || fail "Download von GitHub fehlgeschlagen"
    SRC=$(ls -d "$TMP"/x/*/ | head -n1); SRC=${SRC%/}
fi

stop_service
mkdir -p "$DIR"
if [ "$SRC" != "$DIR" ]; then
    rm -rf "$DIR/sentinel" "$DIR/static"
    for f in app.py VERSION requirements.txt install.sh README.md LICENSE CHANGELOG.md MANIFEST update_hook.py .gitignore; do
        [ -f "$SRC/$f" ] && cp -f "$SRC/$f" "$DIR/$f"
    done
    cp -r "$SRC/sentinel" "$DIR/sentinel"
    cp -r "$SRC/static" "$DIR/static"
    [ -d "$SRC/docs" ] && { rm -rf "$DIR/docs"; cp -r "$SRC/docs" "$DIR/docs"; }
fi
chmod +x "$DIR/install.sh" 2>/dev/null
mkdir -p "$DIR/data"
find "$DIR" -name "__pycache__" -type d -exec rm -rf {} + 2>/dev/null

# ---------------------------------------------------------------------------
# 3) numpy - fehlt es als Systempaket (OpenWrt), fertiges Paket per pip nach $DIR/.pylibs
# ---------------------------------------------------------------------------
if PYTHONPATH="$DIR/.pylibs" python3 -c "import numpy" 2>/dev/null; then
    log "numpy vorhanden: $(PYTHONPATH="$DIR/.pylibs" python3 -c 'import numpy; print(numpy.__version__)')"
else
    log "Installiere numpy (pip, fertiges Paket) ..."
    python3 -m pip --version >/dev/null 2>&1 || { [ $SYS = openwrt ] && opkg install python3-pip >/dev/null 2>&1; }
    python3 -m pip install --no-cache-dir --disable-pip-version-check --upgrade pip >/dev/null 2>&1
    if ! python3 -m pip install --no-cache-dir --disable-pip-version-check --only-binary=:all: \
            --target "$DIR/.pylibs" numpy; then
        [ $SYS = openwrt ] && opkg install python3-numpy >/dev/null 2>&1
    fi
    PYTHONPATH="$DIR/.pylibs" python3 -c "import numpy" 2>/dev/null || fail "numpy konnte nicht installiert werden"
fi

# ---------------------------------------------------------------------------
# 4) Erstinstallation: Kameras und MQTT aus Sentinel MK1 übernehmen
# ---------------------------------------------------------------------------
if [ ! -f "$DIR/config.json" ]; then
    for old in /opt/Sentinel-MK1/config.json /root/Sentinel-MK1/config.json; do
        [ -f "$old" ] || continue
        log "Übernehme Kameras und MQTT aus $old"
        python3 - "$old" "$DIR/config.json" <<'PYEOF'
import json, sys
old = json.loads(open(sys.argv[1], "rb").read().decode("utf-8-sig"))
new = {"streams": old.get("streams") or []}
if isinstance(old.get("mqtt"), dict):
    m = dict(old["mqtt"])
    m["prefix"] = "sentinel2"       # eigene Topics, damit MK1 und MK2 parallel laufen koennen
    for k in ("publish_detections",):
        m.pop(k, None)
    new["mqtt"] = m
open(sys.argv[2], "w", encoding="utf-8").write(json.dumps(new, indent=2, ensure_ascii=False))
PYEOF
        break
    done
fi

# ---------------------------------------------------------------------------
# 5) Port: Parameter > config.json > 8098
# ---------------------------------------------------------------------------
if [ -n "$PORT" ]; then
    python3 - "$DIR/config.json" "$PORT" <<'PYEOF'
import json, os, sys
f, p = sys.argv[1], int(sys.argv[2])
d = {}
if os.path.exists(f):
    try:
        d = json.loads(open(f, "rb").read().decode("utf-8-sig"))
    except Exception:
        d = {}
d.setdefault("server", {})["port"] = p
open(f, "w", encoding="utf-8").write(json.dumps(d, indent=2, ensure_ascii=False))
PYEOF
fi
PORT=$(python3 - "$DIR/config.json" <<'PYEOF'
import json, sys
try:
    print(int(json.load(open(sys.argv[1])).get("server", {}).get("port", 8098)))
except Exception:
    print(8098)
PYEOF
)
[ -n "$PORT" ] || PORT=8098

# ---------------------------------------------------------------------------
# 6) Dienst mit Autostart
# ---------------------------------------------------------------------------
PY=$(command -v python3)
if [ $INIT = systemd ]; then
    cat > /etc/systemd/system/$SERVICE.service <<UNIT
[Unit]
Description=Sentinel MK2 - Bewegungserkennung für RTSP-Kameras
After=network-online.target
Wants=network-online.target

[Service]
WorkingDirectory=$DIR
ExecStart=$PY $DIR/app.py
Environment=PYTHONUNBUFFERED=1 PYTHONPATH=$DIR/.pylibs
Restart=always
RestartSec=5
Nice=5

[Install]
WantedBy=multi-user.target
UNIT
    systemctl daemon-reload
    systemctl enable $SERVICE >/dev/null 2>&1
    systemctl restart $SERVICE
    LOGCMD="journalctl -u $SERVICE -f"
elif [ $INIT = procd ]; then
    cat > /etc/init.d/$SERVICE <<INIT_EOF
#!/bin/sh /etc/rc.common
# Sentinel MK2 - Bewegungserkennung für RTSP-Kameras
START=96
STOP=10
USE_PROCD=1
start_service() {
    procd_open_instance $SERVICE
    procd_set_param command /bin/sh -c '[ -r /etc/TZ ] && export TZ="\$(cat /etc/TZ)"; cd "$DIR" && exec $PY app.py'
    procd_set_param env PYTHONPATH="$DIR/.pylibs" PYTHONUNBUFFERED=1
    procd_set_param respawn 3600 5 0
    procd_set_param stdout 1
    procd_set_param stderr 1
    procd_close_instance
}
INIT_EOF
    chmod +x /etc/init.d/$SERVICE
    /etc/init.d/$SERVICE enable
    /etc/init.d/$SERVICE start
    LOGCMD="logread -e sentinel -f"
else
    log "Kein systemd/procd gefunden - Start von Hand: cd $DIR && PYTHONPATH=.pylibs python3 app.py"
    LOGCMD="(Ausgabe im Terminal)"
fi

# ---------------------------------------------------------------------------
# 7) Firewall
# ---------------------------------------------------------------------------
if [ $FIREWALL = 1 ]; then
    if command -v uci >/dev/null 2>&1; then
        uci -q delete firewall.sentinel_mk2
        uci set firewall.sentinel_mk2=rule
        uci set firewall.sentinel_mk2.name='Allow-Sentinel-MK2'
        uci set firewall.sentinel_mk2.src='wan'
        uci set firewall.sentinel_mk2.proto='tcp'
        uci set firewall.sentinel_mk2.dest_port="$PORT"
        uci set firewall.sentinel_mk2.target='ACCEPT'
        uci commit firewall
        /etc/init.d/firewall reload >/dev/null 2>&1
    elif command -v ufw >/dev/null 2>&1 && ufw status 2>/dev/null | grep -q "Status: active"; then
        ufw allow "$PORT/tcp" >/dev/null 2>&1 && log "ufw: Port $PORT freigegeben"
    fi
fi

# ---------------------------------------------------------------------------
# 8) System-Monitor-MQTT-MK1 (optional)
# ---------------------------------------------------------------------------
if [ "$SYSMON" = ask ]; then
    SYSMON=0
    if [ -d /opt/System-Monitor-MQTT-MK1 ] || [ -d /root/System-Monitor-MQTT-MK1 ]; then
        SYSMON=1
    elif [ -t 0 ]; then
        printf "[Sentinel MK2] System-Monitor-MQTT-MK1 (CPU, RAM, Temperaturen per MQTT) mitinstallieren? [j/N] "
        read -r a
        case "$a" in j|J|y|Y|ja|Ja) SYSMON=1 ;; esac
    fi
fi
if [ "$SYSMON" = 1 ]; then
    log "Installiere/aktualisiere System-Monitor-MQTT-MK1 von GitHub ..."
    if fetch "https://raw.githubusercontent.com/Scorch1262/System-Monitor-MQTT-MK1/main/install.sh" /tmp/sysmon-install.sh; then
        sh < /tmp/sysmon-install.sh || log "WARNUNG: System-Monitor-Installation fehlgeschlagen (später unter Einstellungen erneut versuchen)"
    else
        log "WARNUNG: System-Monitor nicht ladbar (später unter Einstellungen → System-Monitor)"
    fi
fi

[ -n "$TMP" ] && rm -rf "$TMP"

# ---------------------------------------------------------------------------
# 9) Prüfen
# ---------------------------------------------------------------------------
listening() {
    if command -v ss >/dev/null 2>&1; then ss -lnt 2>/dev/null | grep -q ":$PORT "
    else netstat -lnt 2>/dev/null | grep -q ":$PORT "
    fi
}
i=0
while [ $i -lt 25 ]; do
    listening && break
    i=$((i+1)); sleep 1
done
IPS=$(ip -4 -o addr show 2>/dev/null | awk '{print $4}' | cut -d/ -f1 | grep -v '^127\.' | tr '\n' ' ')
echo
if listening; then
    log "OK - Sentinel MK2 v$VERSION läuft auf Port $PORT"
    for ip in $IPS; do log "   http://$ip:$PORT/"; done
else
    log "WARNUNG: Port $PORT noch nicht erreichbar. Protokoll: $LOGCMD"
fi
log "Kameras unter Einstellungen -> Streams eintragen (RTSP-Substream empfohlen)."
exit 0
