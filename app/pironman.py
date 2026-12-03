import json
import subprocess

CTL_PATH = "/opt/rpi-dashboard/pironman-ctl"
TIMEOUT_SECONDS = 30


class PironmanError(Exception):
    def __init__(self, message, status_code=500):
        super().__init__(message)
        self.status_code = status_code


def run_ctl(*args, ctl_path=CTL_PATH):
    """Run the root helper via sudo and return its parsed JSON output."""
    try:
        res = subprocess.run(
            ["sudo", "-n", ctl_path, *args],
            capture_output=True, text=True, timeout=TIMEOUT_SECONDS,
        )
    except (OSError, subprocess.TimeoutExpired) as e:
        raise PironmanError(str(e)) from e
    if res.returncode == 2:
        raise PironmanError(res.stderr.strip() or "invalid request", 400)
    if res.returncode == 3:
        raise PironmanError("pironman is not installed", 404)
    if res.returncode != 0:
        raise PironmanError(res.stderr.strip() or f"pironman-ctl exited {res.returncode}")
    try:
        return json.loads(res.stdout)
    except ValueError as e:
        raise PironmanError("invalid response from pironman-ctl") from e


def status(runner=run_ctl):
    try:
        return runner("status")
    except PironmanError:
        # Helper missing or sudo not configured (e.g. local development): treat as not installed.
        return {"installed": False}
