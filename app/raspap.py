"""Read-only RaspAP access point status, plus the sudo bridge to raspap-ctl for actions.

Everything here is read directly from hostapd.conf, `iw`, `ip` and the dnsmasq leases file, so
no RaspAP REST API key is needed. The Wi-Fi passphrase is only ever used for the join QR code.
"""
import json
import os
import re
import socket
import subprocess
import threading
import time

RASPAP_DIR = "/etc/raspap"
HOSTAPD_CONF = "/etc/hostapd/hostapd.conf"
LEASES_FILE = "/var/lib/misc/dnsmasq.leases"
CTL_PATH = "/opt/rpi-dashboard/raspap-ctl"
CMD_TIMEOUT_SECONDS = 5
CTL_TIMEOUT_SECONDS = 60
ONLINE_PROBE = ("1.1.1.1", 53)
ONLINE_CACHE_SECONDS = 30
# iw and ip live in sbin, which isn't on the service's default PATH.
_ENV = {"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LC_ALL": "C"}


class RaspAPError(Exception):
    def __init__(self, message, status_code=500):
        super().__init__(message)
        self.status_code = status_code


def run_command(*args):
    """Run a read-only command, returning stdout, or None if it failed."""
    try:
        res = subprocess.run(args, capture_output=True, text=True,
                             timeout=CMD_TIMEOUT_SECONDS, env=_ENV)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return res.stdout if res.returncode == 0 else None


def run_ctl(*args, ctl_path=CTL_PATH):
    """Run the root helper via sudo and return its parsed JSON output."""
    try:
        res = subprocess.run(
            ["sudo", "-n", ctl_path, *args],
            capture_output=True, text=True, timeout=CTL_TIMEOUT_SECONDS,
        )
    except (OSError, subprocess.TimeoutExpired) as e:
        raise RaspAPError(str(e)) from e
    if res.returncode == 2:
        raise RaspAPError(res.stderr.strip() or "invalid request", 400)
    if res.returncode == 3:
        raise RaspAPError("RaspAP is not installed", 404)
    if res.returncode != 0:
        raise RaspAPError(res.stderr.strip() or f"raspap-ctl exited {res.returncode}")
    try:
        return json.loads(res.stdout)
    except ValueError as e:
        raise RaspAPError("invalid response from raspap-ctl") from e


def parse_hostapd_conf(text):
    values = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip()
    return values


def band_for(hw_mode, channel):
    if hw_mode == "a" or (channel is not None and channel > 14):
        return "5 GHz"
    if hw_mode in ("b", "g") or channel is not None:
        return "2.4 GHz"
    return None


def parse_station_dump(text):
    stations = []
    current = None
    for line in text.splitlines():
        m = re.match(r"^Station ([0-9a-f:]{17})", line, re.I)
        if m:
            current = {"mac": m.group(1).lower(), "signal_dbm": None, "connected_seconds": None}
            stations.append(current)
            continue
        if current is None or ":" not in line:
            continue
        key, value = (s.strip() for s in line.split(":", 1))
        if key == "signal":
            m = re.match(r"-?\d+", value)
            current["signal_dbm"] = int(m.group(0)) if m else None
        elif key == "connected time":
            m = re.match(r"\d+", value)
            current["connected_seconds"] = int(m.group(0)) if m else None
    return stations


def parse_leases(text):
    """Map MAC -> {ip, hostname} from a dnsmasq leases file."""
    leases = {}
    for line in text.splitlines():
        parts = line.split()
        if len(parts) >= 4:
            leases[parts[1].lower()] = {
                "ip": parts[2],
                "hostname": None if parts[3] == "*" else parts[3],
            }
    return leases


def parse_default_route(text):
    """Return (iface, src) for the first default route."""
    for line in text.splitlines():
        words = line.split()
        if words[:1] == ["default"]:
            iface = words[words.index("dev") + 1] if "dev" in words[:-1] else None
            src = words[words.index("src") + 1] if "src" in words[:-1] else None
            return iface, src
    return None, None


def parse_ipv4(text):
    m = re.search(r"\binet (\d+\.\d+\.\d+\.\d+)", text or "")
    return m.group(1) if m else None


def _qr_escape(value):
    return re.sub(r'([\\;,:"])', r"\\\1", value)


def wifi_qr_payload(ssid, passphrase, hidden=False):
    """Build the de-facto standard WIFI: string understood by phone camera apps."""
    auth = f"T:WPA;P:{_qr_escape(passphrase)};" if passphrase else "T:nopass;"
    return f"WIFI:{auth}S:{_qr_escape(ssid)};{'H:true;' if hidden else ''};"


def _probe_online():
    try:
        with socket.create_connection(ONLINE_PROBE, timeout=1):
            return True
    except OSError:
        return False


class Reader:
    def __init__(self, raspap_dir=RASPAP_DIR, hostapd_conf=HOSTAPD_CONF,
                 leases_file=LEASES_FILE, run=run_command, probe_online=_probe_online):
        self.raspap_dir = raspap_dir
        self.hostapd_conf = hostapd_conf
        self.leases_file = leases_file
        self.run = run
        self.probe_online = probe_online
        self._online = (None, 0.0)
        self._lock = threading.Lock()

    def installed(self):
        return os.path.isdir(self.raspap_dir) and os.path.isfile(self.hostapd_conf)

    def _read(self, path):
        try:
            with open(path) as f:
                return f.read()
        except OSError:
            return None

    def _config(self):
        text = self._read(self.hostapd_conf)
        cfg = parse_hostapd_conf(text) if text is not None else {}
        iface = cfg.get("interface") or "wlan0"
        ssid = cfg.get("ssid")
        if not ssid:
            m = re.search(r"^\s*ssid (.+)$", self.run("iw", "dev", iface, "info") or "", re.M)
            ssid = m.group(1).strip() if m else None
        try:
            channel = int(cfg.get("channel", ""))
        except ValueError:
            channel = None
        return {
            "interface": iface,
            "ssid": ssid,
            "channel": channel,
            "band": band_for(cfg.get("hw_mode"), channel),
            "hidden": cfg.get("ignore_broadcast_ssid", "0") not in ("", "0"),
            "passphrase": cfg.get("wpa_passphrase"),
            "readable": text is not None,
        }

    def _stations(self, iface):
        out = self.run("iw", "dev", iface, "station", "dump")
        return None if out is None else parse_station_dump(out)

    def summary(self):
        """Small payload for the main screen, or None when RaspAP isn't installed."""
        if not self.installed():
            return None
        cfg = self._config()
        stations = self._stations(cfg["interface"])
        return {"ssid": cfg["ssid"], "clients": None if stations is None else len(stations)}

    def _online_cached(self):
        with self._lock:
            value, at = self._online
            if value is None or time.monotonic() - at > ONLINE_CACHE_SECONDS:
                value = self.probe_online()
                self._online = (value, time.monotonic())
            return value

    def details(self):
        if not self.installed():
            return {"installed": False}
        cfg = self._config()
        iface = cfg["interface"]
        stations = self._stations(iface)
        leases = parse_leases(self._read(self.leases_file) or "")
        clients = []
        for st in stations or []:
            lease = leases.get(st["mac"], {})
            clients.append({**st, "ip": lease.get("ip"), "hostname": lease.get("hostname")})
        clients.sort(key=lambda c: (c["hostname"] or "~").lower())
        uplink_iface, uplink_ip = parse_default_route(
            self.run("ip", "-4", "route", "show", "default") or "")
        if uplink_iface and not uplink_ip:
            uplink_ip = parse_ipv4(self.run("ip", "-4", "-o", "addr", "show", "dev", uplink_iface))
        # `show` exits 0 whatever the state, unlike `is-active`.
        hostapd = (self.run("systemctl", "show", "-p", "ActiveState", "--value", "hostapd.service")
                   or "").strip() or "unknown"
        return {
            "installed": True,
            "interface": iface,
            "ssid": cfg["ssid"],
            "channel": cfg["channel"],
            "band": cfg["band"],
            "hostapd": hostapd,
            "ap_ip": parse_ipv4(self.run("ip", "-4", "-o", "addr", "show", "dev", iface)),
            "clients": None if stations is None else len(clients),
            "stations": clients,
            "uplink": {
                "interface": uplink_iface,
                "ip": uplink_ip,
                "online": self._online_cached() if uplink_iface else False,
            },
            "qr_available": bool(cfg["readable"] and cfg["ssid"]),
        }

    def qr_payload(self):
        if not self.installed():
            return None
        cfg = self._config()
        # Without the config we can't tell whether there is a passphrase.
        if not (cfg["readable"] and cfg["ssid"]):
            return None
        return wifi_qr_payload(cfg["ssid"], cfg["passphrase"], cfg["hidden"])
