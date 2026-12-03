import subprocess
import threading

UPTIME_PATH = "/proc/uptime"

COMMANDS = {
    "restart": ["sudo", "-n", "/usr/bin/systemctl", "reboot"],
    "shutdown": ["sudo", "-n", "/usr/bin/systemctl", "poweroff"],
}


def read_uptime_seconds(path=UPTIME_PATH):
    with open(path) as f:
        return int(float(f.read().split()[0]))


def format_uptime(seconds):
    days, rem = divmod(int(seconds), 86400)
    hours, rem = divmod(rem, 3600)
    minutes = rem // 60
    if days:
        return f"{days}d {hours}h {minutes}m"
    if hours:
        return f"{hours}h {minutes}m"
    return f"{minutes}m"


def run_power_action(action, delay=1.0):
    """Run reboot/poweroff after a short delay so the HTTP response can be sent first."""
    cmd = COMMANDS[action]
    timer = threading.Timer(delay, subprocess.run, args=(cmd,), kwargs={"check": False})
    timer.daemon = True
    timer.start()
    return timer
