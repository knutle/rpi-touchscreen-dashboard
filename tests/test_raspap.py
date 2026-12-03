import os
import subprocess
import sys
from pathlib import Path

import pytest

from app import create_app, raspap

HEADERS = {"X-Requested-With": "rpi-dashboard"}
CTL = Path(__file__).resolve().parent.parent / "deploy" / "raspap-ctl"

HOSTAPD_CONF = """driver=nl80211
ctrl_interface=/var/run/hostapd
interface=wlan0
hw_mode=g
channel=1
ssid=krispy
wpa_passphrase=s3cret;pass
country_code=NO
"""

STATION_DUMP = """Station 56:ab:fa:b0:32:87 (on wlan0)
\tinactive time:\t120 ms
\trx bytes:\t12345
\tsignal:  \t-47 [-49, -50] dBm
\tsignal avg:\t-48 dBm
\tconnected time:\t3725 seconds
Station 0e:3d:8e:72:17:23 (on wlan0)
\tsignal:  \t-61 dBm
\tconnected time:\t42 seconds
"""

LEASES = """1796355789 0e:3d:8e:72:17:23 10.3.141.215 iPhone 01:0e:3d:8e:72:17:23
1796355792 56:ab:fa:b0:32:87 10.3.141.207 * 01:56:ab:fa:b0:32:87
"""

COMMANDS = {
    ("iw", "dev", "wlan0", "station", "dump"): STATION_DUMP,
    ("ip", "-4", "route", "show", "default"):
        "default via 10.42.0.1 dev eth0 proto dhcp src 10.42.0.82 metric 100\n",
    ("ip", "-4", "-o", "addr", "show", "dev", "wlan0"):
        "3: wlan0    inet 10.3.141.1/24 brd 10.3.141.255 scope global wlan0\n",
    ("systemctl", "show", "-p", "ActiveState", "--value", "hostapd.service"): "active\n",
}


@pytest.fixture
def reader(tmp_path):
    (tmp_path / "raspap").mkdir()
    conf = tmp_path / "hostapd.conf"
    conf.write_text(HOSTAPD_CONF)
    leases = tmp_path / "leases"
    leases.write_text(LEASES)
    return raspap.Reader(
        raspap_dir=str(tmp_path / "raspap"), hostapd_conf=str(conf), leases_file=str(leases),
        run=lambda *args: COMMANDS.get(args), probe_online=lambda: True,
    )


def test_parse_station_dump():
    assert raspap.parse_station_dump(STATION_DUMP) == [
        {"mac": "56:ab:fa:b0:32:87", "signal_dbm": -47, "connected_seconds": 3725},
        {"mac": "0e:3d:8e:72:17:23", "signal_dbm": -61, "connected_seconds": 42},
    ]


@pytest.mark.parametrize("hw_mode,channel,band", [("g", 1, "2.4 GHz"), ("a", 36, "5 GHz"), (None, None, None)])
def test_band_for(hw_mode, channel, band):
    assert raspap.band_for(hw_mode, channel) == band


def test_wifi_qr_payload_escapes_special_characters():
    assert raspap.wifi_qr_payload('my;net', 'p:a"s\\s') == 'WIFI:T:WPA;P:p\\:a\\"s\\\\s;S:my\\;net;;'
    assert raspap.wifi_qr_payload("open", None, hidden=True) == "WIFI:T:nopass;S:open;H:true;;"


def test_summary(reader):
    assert reader.summary() == {"ssid": "krispy", "clients": 2}


def test_summary_when_not_installed(tmp_path):
    assert raspap.Reader(raspap_dir=str(tmp_path / "missing")).summary() is None


def test_details_joins_leases_and_omits_passphrase(reader):
    data = reader.details()
    assert data["ssid"] == "krispy"
    assert data["channel"] == 1 and data["band"] == "2.4 GHz"
    assert data["ap_ip"] == "10.3.141.1"
    assert data["hostapd"] == "active"
    assert data["uplink"] == {"interface": "eth0", "ip": "10.42.0.82", "online": True}
    assert [(c["hostname"], c["ip"]) for c in data["stations"]] == [
        ("iPhone", "10.3.141.215"), (None, "10.3.141.207"),
    ]
    assert "s3cret" not in repr(data)


def test_clients_unknown_when_iw_fails(reader):
    reader.run = lambda *args: None
    assert reader.summary()["clients"] is None


def test_qr_unavailable_without_readable_config(reader):
    os.chmod(reader.hostapd_conf, 0)
    if os.access(reader.hostapd_conf, os.R_OK):
        pytest.skip("running as root")
    reader.run = lambda *args: "Interface wlan0\n\tssid krispy\n\ttype AP\n" if "info" in args else None
    assert reader.summary()["ssid"] == "krispy"
    assert reader.qr_payload() is None
    assert reader.details()["qr_available"] is False


@pytest.fixture
def ctl_calls():
    return []


@pytest.fixture
def client(reader, ctl_calls):
    def runner(*args):
        ctl_calls.append(args)
        return {"ok": True, "service": args[1], "state": "active"}

    return create_app(power_action=lambda a: None, raspap_reader=reader,
                      raspap_runner=runner).test_client()


def test_status_includes_raspap_summary(client):
    assert client.get("/api/status").get_json()["raspap"] == {"ssid": "krispy", "clients": 2}


def test_raspap_endpoint(client):
    data = client.get("/api/raspap").get_json()
    assert data["installed"] is True and data["clients"] == 2


def test_qr_svg(client):
    res = client.get("/api/raspap/qr.svg")
    assert res.status_code == 200
    assert res.mimetype == "image/svg+xml"
    assert res.headers["Cache-Control"] == "no-store"
    assert res.data.lstrip().startswith(b"<svg")


def test_qr_svg_404_when_not_installed(tmp_path):
    app = create_app(raspap_reader=raspap.Reader(raspap_dir=str(tmp_path / "missing")))
    assert app.test_client().get("/api/raspap/qr.svg").status_code == 404


@pytest.mark.parametrize("service", ["hostapd", "dnsmasq"])
def test_restart_service(client, ctl_calls, service):
    res = client.post(f"/api/raspap/restart/{service}", headers=HEADERS)
    assert res.status_code == 200
    assert ctl_calls == [("restart", service)]


def test_restart_requires_header(client, ctl_calls):
    assert client.post("/api/raspap/restart/hostapd").status_code == 403
    assert ctl_calls == []


def test_restart_rejects_unknown_service(client, ctl_calls):
    assert client.post("/api/raspap/restart/sshd", headers=HEADERS).status_code == 400
    assert ctl_calls == []


def test_restart_maps_helper_errors(reader):
    def failing(*args):
        raise raspap.RaspAPError("RaspAP is not installed", 404)

    client = create_app(raspap_reader=reader, raspap_runner=failing).test_client()
    res = client.post("/api/raspap/restart/hostapd", headers=HEADERS)
    assert res.status_code == 404
    assert "not installed" in res.get_json()["error"]


# --- deploy/raspap-ctl ---------------------------------------------------------

needs_non_root = pytest.mark.skipif(os.geteuid() == 0, reason="test overrides are ignored as root")


@pytest.fixture
def ctl_env(tmp_path):
    (tmp_path / "raspap").mkdir()
    log = tmp_path / "systemctl.log"
    systemctl = tmp_path / "systemctl"
    systemctl.write_text(f'#!/bin/sh\necho "$*" >> {log}\n[ "$1" = is-active ] && echo active\nexit 0\n')
    systemctl.chmod(0o755)
    return {
        "log": log,
        "dir": tmp_path,
        "vars": {**os.environ, "RASPAP_DIR": str(tmp_path / "raspap"),
                 "RASPAP_SYSTEMCTL": str(systemctl)},
    }


def run_ctl(ctl_env, *args):
    return subprocess.run([sys.executable, str(CTL), *args], env=ctl_env["vars"],
                          capture_output=True, text=True)


@needs_non_root
@pytest.mark.parametrize("service", ["hostapd", "dnsmasq"])
def test_ctl_restart(ctl_env, service):
    res = run_ctl(ctl_env, "restart", service)
    assert res.returncode == 0, res.stderr
    assert f"restart {service}.service" in ctl_env["log"].read_text()


@needs_non_root
@pytest.mark.parametrize("args", [[], ["restart"], ["restart", "sshd"], ["stop", "hostapd"],
                                  ["restart", "hostapd", "x"]])
def test_ctl_rejects_invalid(ctl_env, args):
    res = run_ctl(ctl_env, *args)
    assert res.returncode == 2
    assert not ctl_env["log"].exists()


@needs_non_root
def test_ctl_not_installed(ctl_env):
    (ctl_env["dir"] / "raspap").rmdir()
    assert run_ctl(ctl_env, "restart", "hostapd").returncode == 3
