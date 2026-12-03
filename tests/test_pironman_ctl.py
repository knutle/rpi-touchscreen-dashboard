import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

CTL = Path(__file__).resolve().parent.parent / "deploy" / "pironman-ctl"

CONFIG = """[all]
# rgb_style, rgb strip display style
temp_unit = C
fan_temp = 50
screen_always_on = False
rgb_enable = True
rgb_style = breath
rgb_color = 0a1aff
rgb_blink_speed = 50
rgb_pin = 21
"""

pytestmark = pytest.mark.skipif(os.geteuid() == 0, reason="test overrides are ignored as root")


@pytest.fixture
def env(tmp_path):
    conf = tmp_path / "config.txt"
    conf.write_text(CONFIG)
    main = tmp_path / "main.py"
    main.write_text(f"import sys\nopen({str(tmp_path / 'main.log')!r}, 'a').write(' '.join(sys.argv[1:]) + '\\n')\n")
    log = tmp_path / "systemctl.log"
    systemctl = tmp_path / "systemctl"
    # Fake systemctl: logs calls; reports "deactivating" until a SIGKILL if STUCK file exists.
    systemctl.write_text(f"""#!/bin/sh
echo "$*" >> {log}
if [ "$1" = is-active ]; then
  if [ -f {tmp_path}/STUCK ] && ! grep -q SIGKILL {log}; then echo deactivating; else echo inactive; fi
fi
""")
    systemctl.chmod(0o755)
    return {
        "dir": tmp_path,
        "conf": conf,
        "log": log,
        "vars": {
            **os.environ,
            "PIRONMAN_CONF": str(conf),
            "PIRONMAN_MAIN": str(main),
            "PIRONMAN_SYSTEMCTL": str(systemctl),
            "PIRONMAN_PYTHON": sys.executable,
            "PIRONMAN_STOP_GRACE": "0.5",
        },
    }


def run(env, *args):
    return subprocess.run([sys.executable, str(CTL), *args], env=env["vars"],
                          capture_output=True, text=True)


def systemctl_calls(env):
    return env["log"].read_text().splitlines() if env["log"].exists() else []


def test_status(env):
    res = run(env, "status")
    assert res.returncode == 0, res.stderr
    data = json.loads(res.stdout)
    assert data["installed"] is True
    assert data["service"] == "inactive"
    assert data["rgb_enable"] is True
    assert data["screen_always_on"] is False
    assert data["rgb_blink_speed"] == 50
    assert data["fan_temp"] == 50
    assert data["rgb_style"] == "breath"


def test_status_not_installed(env):
    env["conf"].unlink()
    res = run(env, "status")
    assert res.returncode == 0
    assert json.loads(res.stdout) == {"installed": False}
    assert run(env, "restart").returncode == 3


@pytest.mark.parametrize(
    "key,value,expected_line",
    [
        ("rgb_enable", "off", "rgb_enable = False"),
        ("screen_always_on", "on", "screen_always_on = True"),
        ("rgb_style", "colorful_leap", "rgb_style = colorful_leap"),
        ("rgb_color", "#FFA500", "rgb_color = ffa500"),
        ("rgb_blink_speed", "100", "rgb_blink_speed = 100"),
        ("fan_temp", "30", "fan_temp = 30"),
    ],
)
def test_set_updates_config_and_restarts(env, key, value, expected_line):
    res = run(env, "set", key, value)
    assert res.returncode == 0, res.stderr
    lines = env["conf"].read_text().splitlines()
    assert expected_line in lines
    assert len(lines) == len(CONFIG.splitlines())
    assert "rgb_pin = 21" in lines
    calls = systemctl_calls(env)
    assert calls[0] == "stop --no-block pironman.service"
    assert calls.index("start pironman.service") > 0
    assert "kill --signal=SIGKILL pironman.service" not in calls
    assert (env["dir"] / "main.log").read_text() == "close_rgb\n"


def test_set_appends_missing_key(env):
    env["conf"].write_text("[all]\nrgb_enable = True")
    assert run(env, "set", "fan_temp", "60").returncode == 0
    assert env["conf"].read_text() == "[all]\nrgb_enable = True\nfan_temp = 60\n"


@pytest.mark.parametrize(
    "args",
    [
        ("set", "rgb_color", "0a1aff:g;s/x/y"),
        ("set", "rgb_color", "12345"),
        ("set", "rgb_style", "rainbow"),
        ("set", "rgb_blink_speed", "101"),
        ("set", "fan_temp", "29"),
        ("set", "fan_temp", "-5"),
        ("set", "rgb_enable", "maybe"),
        ("set", "rgb_pin", "10"),
        ("set", "fan_temp"),
        ("bogus",),
        (),
    ],
)
def test_rejects_invalid_input(env, args):
    res = run(env, *args)
    assert res.returncode == 2
    assert env["conf"].read_text() == CONFIG
    assert systemctl_calls(env) == []


def test_restart_force_kills_stuck_service(env):
    (env["dir"] / "STUCK").touch()
    res = run(env, "restart")
    assert res.returncode == 0, res.stderr
    calls = systemctl_calls(env)
    assert calls.index("start pironman.service") > calls.index("kill --signal=SIGKILL pironman.service")
