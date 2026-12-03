import pytest

from app import create_app, pironman, system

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
    assert b'id="sys-open"' in res.data
    assert b'id="reload"' in res.data
    assert b'id="sec-toggle"' in res.data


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


class FakePironman:
    def __init__(self, installed=True):
        self.calls = []
        self.state = {"installed": installed, "service": "active", "rgb_enable": True}

    def __call__(self, *args):
        self.calls.append(args)
        if args[:2] == ("set", "rgb_style") and args[2] == "bogus":
            raise pironman.PironmanError("unknown style", 400)
        return self.state


@pytest.fixture
def pm():
    return FakePironman()


@pytest.fixture
def pm_client(pm):
    return create_app(power_action=lambda a: None, pironman_runner=pm).test_client()


def test_pironman_status(pm_client, pm):
    assert pm_client.get("/api/pironman").get_json()["installed"] is True
    assert pm.calls == [("status",)]


def test_pironman_status_when_helper_unavailable():
    def failing(*args):
        raise pironman.PironmanError("sudo: a password is required")

    client = create_app(pironman_runner=failing).test_client()
    assert client.get("/api/pironman").get_json() == {"installed": False}


@pytest.mark.parametrize(
    "value,expected",
    [(True, "on"), (False, "off"), (55, "55"), ("breath", "breath")],
)
def test_pironman_set_passes_value_as_string(pm_client, pm, value, expected):
    res = pm_client.post("/api/pironman/set", json={"key": "k", "value": value}, headers=HEADERS)
    assert res.status_code == 200
    assert pm.calls == [("set", "k", expected)]


def test_pironman_set_maps_helper_errors(pm_client):
    res = pm_client.post(
        "/api/pironman/set", json={"key": "rgb_style", "value": "bogus"}, headers=HEADERS
    )
    assert res.status_code == 400
    assert "unknown style" in res.get_json()["error"]


@pytest.mark.parametrize("body", [None, {"key": "k"}, {"key": 1, "value": "x"}, {"key": "k", "value": [1]}])
def test_pironman_set_rejects_bad_body(pm_client, pm, body):
    res = pm_client.post("/api/pironman/set", json=body, headers=HEADERS)
    assert res.status_code == 400
    assert pm.calls == []


@pytest.mark.parametrize("path", ["/api/pironman/restart", "/api/pironman/set"])
def test_pironman_actions_require_header(pm_client, pm, path):
    assert pm_client.post(path, json={"key": "k", "value": "v"}).status_code == 403
    assert pm.calls == []


def test_pironman_restart(pm_client, pm):
    assert pm_client.post("/api/pironman/restart", headers=HEADERS).status_code == 200
    assert pm.calls == [("restart",)]
