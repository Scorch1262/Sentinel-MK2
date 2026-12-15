"""Geraeteerkennung (PC, Raspberry Pi, OpenWrt-Router ...) und Systemwerte fuer die Kopfzeile."""
import glob
import os
import platform
import re
import time

_CACHE = {}


def is_openwrt():
    return os.path.exists("/etc/openwrt_release")


def has_systemd():
    return os.path.isdir("/run/systemd/system")


def _read(p):
    try:
        return open(p, "rb").read().decode("utf-8", "replace").strip("\x00 \n")
    except Exception:
        return ""


def model_name():
    for p in ("/proc/device-tree/model", "/sys/firmware/devicetree/base/model",
              "/sys/class/dmi/id/product_name"):
        v = _read(p)
        if v and v.lower() not in ("to be filled by o.e.m.", "system product name", "default string"):
            return v
    return ""


def os_name():
    if "os" not in _CACHE:
        name = ""
        t = _read("/etc/openwrt_release")
        m = re.search(r"DISTRIB_DESCRIPTION=['\"]?([^'\"\n]+)", t)
        if m:
            name = m.group(1)
        if not name:
            t = _read("/etc/os-release")
            m = re.search(r'PRETTY_NAME="?([^"\n]+)', t)
            name = m.group(1) if m else platform.system()
        _CACHE["os"] = name
    return _CACHE["os"]


def cpu_name():
    if "cpu" not in _CACHE:
        name = ""
        for line in _read("/proc/cpuinfo").splitlines():
            if re.match(r"(model name|Hardware|cpu model)\s*:", line):
                name = line.split(":", 1)[1].strip()
                break
        _CACHE["cpu"] = "%s, %d Kerne, %s" % (name or platform.machine(), os.cpu_count() or 1, platform.machine())
    return _CACHE["cpu"]


def platform_name():
    return " · ".join(x for x in (model_name(), os_name()) if x) or "Linux"


_LAST = {}


def cpu_load():
    """CPU-Auslastung in % seit dem letzten Aufruf (aus /proc/stat)."""
    try:
        v = [int(x) for x in open("/proc/stat").readline().split()[1:]]
        idle, total = v[3] + (v[4] if len(v) > 4 else 0), sum(v)
        p = _LAST.get("cpu")
        _LAST["cpu"] = (idle, total, time.time())
        if not p or total - p[1] <= 0:
            return None
        return round(100.0 * (1 - (idle - p[0]) / float(total - p[1])))
    except Exception:
        return None


def temperature():
    """Hoechste Temperatur der Thermal-Zonen bzw. hwmon-Sensoren in Grad Celsius."""
    best = None
    files = [(z, os.path.join(z, "temp")) for z in glob.glob("/sys/class/thermal/thermal_zone*")]
    files += [(None, f) for f in glob.glob("/sys/class/hwmon/hwmon*/temp*_input")]
    for z, f in files:
        try:
            if z and "pmic" in _read(os.path.join(z, "type")).lower():
                continue
            t = int(open(f).read().strip()) / 1000.0
            if 0 < t < 120 and (best is None or t > best):
                best = t
        except Exception:
            pass
    return round(best) if best is not None else None


def memory():
    """(belegt MB, gesamt MB, Swap belegt MB)"""
    try:
        info = {}
        for line in open("/proc/meminfo"):
            k, v = line.split(":", 1)
            info[k] = int(v.strip().split()[0])
        total = info["MemTotal"]
        avail = info.get("MemAvailable", info.get("MemFree", 0))
        swap = info.get("SwapTotal", 0) - info.get("SwapFree", 0)
        return round((total - avail) / 1024.0), round(total / 1024.0), round(swap / 1024.0)
    except Exception:
        return None


def system_stats():
    m = memory()
    return dict(cpu=cpu_load(), temp=temperature(), mem_used=m[0] if m else None, mem_total=m[1] if m else None,
                swap_used=m[2] if m else None)
