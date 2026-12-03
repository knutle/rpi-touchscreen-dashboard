import pytest

from app import create_app, system

HEADERS = {"X-Requested-With": "rpi-dashboard"}


@pytest.fixture
def calls():
    return []


@pytest.fixture
def client(calls):
    app = create_app(power_action=calls.append, uptime_reader=lambda: 90061)
    return app.test_client()


def test_index_renders(client):
    res = client.get("/")
    assert res.status_code == 200
    assert b'data-action="restart"' in res.data
    assert b'data-action="shutdown"' in res.data


def test_status(client):
    data = client.get("/api/status").get_json()
    assert data["uptime_seconds"] == 90061
    assert data["uptime_human"] == "1d 1h 1m"


@pytest.mark.parametrize("action", ["restart", "shutdown"])
def test_power_action_with_header(client, calls, action):
    res = client.post(f"/api/{action}", headers=HEADERS)
    assert res.status_code == 202
    assert calls == [action]


@pytest.mark.parametrize("action", ["restart", "shutdown"])
def test_power_action_rejected_without_header(client, calls, action):
    assert client.post(f"/api/{action}").status_code == 403
    assert calls == []


def test_power_action_rejects_get(client, calls):
    assert client.get("/api/shutdown", headers=HEADERS).status_code == 405
    assert calls == []


@pytest.mark.parametrize(
    "seconds,expected",
    [(59, "0m"), (3660, "1h 1m"), (2 * 86400 + 5 * 60, "2d 0h 5m")],
)
def test_format_uptime(seconds, expected):
    assert system.format_uptime(seconds) == expected


def test_read_uptime(tmp_path):
    f = tmp_path / "uptime"
    f.write_text("12345.67 54321.00\n")
    assert system.read_uptime_seconds(str(f)) == 12345


def test_run_power_action_invokes_systemctl(monkeypatch):
    ran = []
    monkeypatch.setattr(system.subprocess, "run", lambda cmd, **kw: ran.append(cmd))
    system.run_power_action("shutdown", delay=0).join()
    assert ran == [["sudo", "-n", "/usr/bin/systemctl", "poweroff"]]
