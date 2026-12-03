# rpi-touchscreen-dashboard

A small dashboard daemon for a Raspberry Pi with a **320x240** touchscreen. It runs a local
web server (Flask + waitress, managed by systemd) and shows:

- current time and date
- system uptime and hostname
- **Restart** and **Shutdown** buttons, each with an on-screen confirmation (auto-cancels after 10 s)

Optionally, the installer configures Chromium to open the dashboard full-screen (kiosk mode)
when the desktop session starts.

## Requirements

- Raspberry Pi OS (Bookworm or newer) with Python 3 — the installer adds `python3-venv`, `curl`
  and `sudo` if missing.
- A working 320x240 display. Driver/overlay setup, rotation and touch calibration depend on your
  specific display and are **not** handled here — follow your display vendor's instructions first.
- For kiosk mode: Raspberry Pi OS **with desktop**, configured to auto-login to the desktop
  (`sudo raspi-config` → *System Options* → *Boot / Auto Login* → *Desktop Autologin*).

## First-time install

```bash
sudo apt update && sudo apt install -y git
git clone https://github.com/knutle/rpi-touchscreen-dashboard.git
cd rpi-touchscreen-dashboard

# Service only:
sudo ./install.sh

# Service + Chromium kiosk autostart for the desktop user (defaults to the user running sudo):
sudo ./install.sh --kiosk
# or explicitly:
sudo ./install.sh --kiosk --user pi

sudo reboot   # kiosk starts on next desktop login
```

The installer:

1. installs missing system packages (and Chromium when `--kiosk` is used)
2. creates a locked-down system user `rpi-dashboard`
3. copies the app to `/opt/rpi-dashboard` and installs Python dependencies into a venv there
4. writes `/etc/default/rpi-dashboard` (only if it doesn't exist yet)
5. installs a sudoers rule letting the service run **only** `systemctl reboot` / `systemctl poweroff`
6. installs, enables and (re)starts `rpi-dashboard.service`
7. checks that `http://localhost:8080/api/status` responds

## Updating

```bash
cd rpi-touchscreen-dashboard
git pull
sudo ./install.sh          # add --kiosk if you want to (re)install the kiosk autostart
```

Re-running the installer is safe: it updates code and dependencies, restarts the service and keeps
your existing `/etc/default/rpi-dashboard`.

## Configuration

Edit `/etc/default/rpi-dashboard`, then `sudo systemctl restart rpi-dashboard`:

| Variable         | Default     | Description                    |
| ---------------- | ----------- | ------------------------------ |
| `DASHBOARD_HOST` | `127.0.0.1` | Address the web server binds to |
| `DASHBOARD_PORT` | `8080`      | Port (the kiosk launcher reads this too) |

> ⚠️ Binding to `0.0.0.0` makes the restart/shutdown buttons reachable by anyone on your network.

## Operating

```bash
systemctl status rpi-dashboard          # service status
journalctl -u rpi-dashboard -f          # logs
sudo systemctl restart rpi-dashboard    # restart the web server
```

To exit kiosk mode temporarily, connect a keyboard and press `Alt+F4`, or SSH in and run
`pkill -f chromium`. To disable it permanently, delete
`~/.config/autostart/rpi-dashboard-kiosk.desktop` for the desktop user.

## Uninstall

```bash
sudo ./install.sh --uninstall
```

Removes the service, sudoers rule, `/opt/rpi-dashboard`, `/etc/default/rpi-dashboard`, kiosk
autostart entries and the `rpi-dashboard` user. Chromium and system packages are left installed.

## HTTP API

| Method | Path            | Description |
| ------ | --------------- | ----------- |
| GET    | `/`             | Dashboard page |
| GET    | `/api/status`   | `{uptime_seconds, uptime_human, hostname, server_time}` |
| POST   | `/api/restart`  | Reboot the Pi (requires header `X-Requested-With: rpi-dashboard`) |
| POST   | `/api/shutdown` | Power off the Pi (requires header `X-Requested-With: rpi-dashboard`) |

The custom header requirement blocks other websites (e.g. in a browser on the same machine) from
triggering a reboot via a cross-site form post.

## Development

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/pytest
DASHBOARD_PORT=8080 .venv/bin/python -m app.server   # open http://localhost:8080
```

Use your browser's dev tools to emulate a 320x240 viewport. Note that the restart/shutdown buttons
will try to run `sudo -n systemctl reboot|poweroff` on your dev machine — this fails harmlessly unless
you have passwordless sudo configured.

## Project layout

```
app/                 Flask app (routes, system helpers, template, static assets)
deploy/              systemd unit, sudoers rule, default config, kiosk launcher + autostart entry
install.sh           install / update / uninstall script
tests/               pytest suite
```
