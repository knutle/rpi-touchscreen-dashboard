# rpi-touchscreen-dashboard

A small dashboard daemon for a Raspberry Pi with a **320x240** touchscreen. It runs a local
web server (Flask + waitress, managed by systemd) and shows:

- current time and date
- system uptime and hostname
- a collapsible **⏻ System** menu with **Refresh page** (reloads the dashboard in the kiosk browser),
  a **Show seconds** toggle for the clock (saved in the kiosk browser, so it survives reboots),
  **Restart** and **Shutdown**. Restart and Shutdown ask for confirmation, which cancels itself after 10 s
- a collapsible **Pironman** control panel (☰), shown only when the SunFounder
  [Pironman](https://github.com/sunfounder/pironman) service is installed
- when [RaspAP](https://raspap.com) is installed: the access point's SSID and connected client count
  under the uptime, plus a collapsible **Wi-Fi AP** panel with AP details, the client list, a Wi-Fi
  join QR code and restart buttons for the access point and DHCP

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

1. installs missing system packages (and Chromium plus `x11-xserver-utils` when `--kiosk` is used)
2. creates a locked-down system user `rpi-dashboard`
3. copies the app to `/opt/rpi-dashboard` and installs Python dependencies into a venv there
4. writes `/etc/default/rpi-dashboard` (only if it doesn't exist yet)
5. installs a sudoers rule letting the service run **only** `systemctl reboot` / `systemctl poweroff`
   and the root-owned helpers `/opt/rpi-dashboard/pironman-ctl` and `/opt/rpi-dashboard/raspap-ctl`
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
`pkill -x chromium`. To disable it permanently, delete
`~/.config/autostart/rpi-dashboard-kiosk.desktop` for the desktop user.

### Restarting the kiosk browser over SSH

Use this to recover a frozen or blank screen without rebooting. If the screen still responds to touch,
**⏻ System → Refresh page** is enough to load an updated dashboard. SSH in as the **desktop user**,
the one the kiosk was installed for (not root):

```bash
ssh pi@raspberrypi.local

# Stop Chromium and wait until it's gone (otherwise the new one just opens a tab in the old one)
pkill -x chromium; while pgrep -x chromium >/dev/null; do sleep 0.5; done

# X11 session (LXDE, or Raspberry Pi OS with X11 selected in raspi-config):
DISPLAY=:0 setsid -f /opt/rpi-dashboard/kiosk.sh >/dev/null 2>&1

# Wayland session (labwc/wayfire, the default on recent Raspberry Pi OS):
WAYLAND_DISPLAY=wayland-0 XDG_RUNTIME_DIR=/run/user/$(id -u) \
  setsid -f /opt/rpi-dashboard/kiosk.sh >/dev/null 2>&1
```

`setsid -f` detaches the browser from your SSH session so it keeps running after you log out.
Not sure which session type you have? Run `pgrep -a 'Xorg|labwc|wayfire'`.

If that doesn't bring the screen back, the desktop session itself is probably stuck. Run `sudo reboot`.

## Pironman control panel

If `/opt/pironman` exists (the SunFounder Pironman case service), a **☰** button appears next to
the System button. It opens a panel showing whether the service is running. The controls are split across three
pages so nothing scrolls. Switch pages with the ◀ ▶ buttons at the bottom or by swiping sideways:

- **LEDs**: turn the RGB strip on or off
- **Style**: cycle through breath, static, leap, flow, raise_up, colorful, colorful_static, colorful_leap
- **Colour**: six preset swatches
- **Speed**: animation speed, 0–100 in steps of 10
- **Fan on at**: fan threshold, 30–80 °C in steps of 5
- **OLED always on**
- **Restart service**

Each change is written to `/opt/pironman/config.txt` and pironman is restarted through systemd.
The LED strip goes dark for a few seconds. The panel closes itself after 30 s without touch input.

The dashboard runs as an unprivileged user, so it can't edit pironman's config or start the service
directly. It calls `sudo -n /opt/rpi-dashboard/pironman-ctl`, a small root-owned helper that accepts
only the settings above, checks their values, and does the restart. Pironman's `main.py` ignores
SIGTERM, so the helper sends SIGKILL if the service hasn't stopped within 3 s. It then clears the
strip (`main.py close_rgb`) and starts the service again.
Other pironman options (`rgb_pin`, temperature unit, …) can't be changed from the dashboard. Use
the `pironman` CLI for those.

If you installed Pironman after the dashboard, reload the page. You don't need to reinstall.

## RaspAP access point

If `/etc/raspap` and `/etc/hostapd/hostapd.conf` exist, the main screen shows a line like
`myssid · 2 clients` below the uptime, and a Wi-Fi button opens the **Wi-Fi AP** panel. The panel
header shows whether hostapd is running. Its pages:

1. **Status**: SSID, channel and band, the AP's own address, the uplink (default-route interface and
   IP), and whether the internet is reachable (a TCP connect to 1.1.1.1:53, cached for 30 s)
2. **Clients**: one row per connected device, with its DHCP hostname (or MAC), IP, signal strength
   and how long it has been connected. Four clients per page, so more clients add more pages.
3. **Actions**:
   - **Show Wi-Fi QR code**: a full-screen code that phones can scan to join. Tap to close. It also
     closes after 30 s.
   - **Restart AP** (hostapd): briefly disconnects all Wi-Fi clients
   - **Restart DHCP** (dnsmasq)

   Both restart buttons ask for confirmation first.

The panel refreshes every 5 s while open and closes itself after 30 s without touch input.

All status comes straight from the system, so no RaspAP API key is needed:

- `hostapd.conf` for the SSID, channel and interface
- `iw dev wlan0 station dump` for the connected clients
- `/var/lib/misc/dnsmasq.leases` for client hostnames and IPs
- `ip` for addresses and the uplink

The RaspAP REST API is read-only, so it can't do the restarts either. Those go through
`sudo -n /opt/rpi-dashboard/raspap-ctl restart hostapd|dnsmasq`, a root-owned helper that can
restart only those two services.

> **Note:** the QR code contains the Wi-Fi passphrase in readable form. Anyone who can see the
> screen while it's open, or who can reach the dashboard's port, can get the passphrase from it. The port is
> localhost-only unless you change `DASHBOARD_HOST`.
> It's served from `/api/raspap/qr.svg` with `Cache-Control: no-store`. The passphrase never
> appears in `/api/raspap`. If the dashboard can't read `hostapd.conf`, the QR button is hidden.

## Uninstall

```bash
sudo ./install.sh --uninstall
```

Removes the service, sudoers rule, `/opt/rpi-dashboard`, `/etc/default/rpi-dashboard`, kiosk
autostart entries and the `rpi-dashboard` user. Chromium and system packages are left installed.

## Hardware conflicts

### WS2812 / NeoPixel LED strips flicker when the dashboard updates

Most 320x240 touchscreens (e.g. `waveshare32b`, ILI9341/ILI9340 + ADS7846) connect over **SPI0**.
If an addressable LED strip is driven from **GPIO10** in SPI mode — the default on the SunFounder
Pironman case (`rgb_pin = 10`) — it shares the SPI0 data line (MOSI) with the display. WS2812 LEDs
have no chip-select, so they read every frame sent to the screen. You'll see wrong colours or
brightness blips each time the dashboard redraws (every second).

Check whether you're affected:

```bash
pinctrl get 10                      # "GPIO10 = SPI0_MOSI"
ls /sys/bus/spi/devices/            # spi0.0 / spi0.1 = display + touch
grep rgb_pin /opt/pironman/config.txt
```

Fix: move the LED data line off SPI. With the Pi powered off, move the strip's data wire from
GPIO10 (header pin 19) to **GPIO21** (header pin 40, PCM), then run:

```bash
sudo pironman -rp 21
sudo reboot
```

If GPIO21 isn't available, GPIO12 (PWM, `sudo pironman -rp 12`) also works, but that turns off analog
audio. There is no software-only fix while both devices share MOSI.

### Dashboard freezes after 10 minutes

By default X blanks the screen after 10 minutes. SPI panels driven by `fbtft` (e.g. `waveshare32b`)
have no backlight control, so they don't go dark. They just stop refreshing, and the clock looks
frozen until you touch the screen. `kiosk.sh` turns off X screen blanking and DPMS (`xset s off s noblank -dpms`)
before it starts Chromium. After updating, restart the kiosk (see
[Restarting the kiosk browser over SSH](#restarting-the-kiosk-browser-over-ssh)) or reboot.

Check the current settings with `DISPLAY=:0 xset q`: you should see `timeout: 0` and
`DPMS is Disabled`. On a Wayland desktop (labwc/wayfire) `xset` has no effect; turn blanking off
with `sudo raspi-config` → *Display Options* → *Screen Blanking* → *No*.

## HTTP API

| Method | Path            | Description |
| ------ | --------------- | ----------- |
| GET    | `/`             | Dashboard page |
| GET    | `/api/status`   | `{uptime_seconds, uptime_human, hostname, server_time, raspap}`. `raspap` is `{ssid, clients}`, or `null` without RaspAP |
| POST   | `/api/restart`  | Reboot the Pi (requires header `X-Requested-With: rpi-dashboard`) |
| POST   | `/api/shutdown` | Power off the Pi (requires header `X-Requested-With: rpi-dashboard`) |
| GET    | `/api/pironman` | Pironman settings and service state, or `{"installed": false}` |
| POST   | `/api/pironman/set` | JSON `{key, value}`: change one setting and restart pironman (requires header) |
| POST   | `/api/pironman/restart` | Restart the pironman service (requires header) |
| GET    | `/api/raspap` | Access point details, clients and uplink, or `{"installed": false}` |
| GET    | `/api/raspap/qr.svg` | Wi-Fi join QR code (SVG, includes the passphrase) |
| POST   | `/api/raspap/restart/<hostapd\|dnsmasq>` | Restart hostapd or dnsmasq (requires header) |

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
deploy/              systemd unit, sudoers rule, default config, kiosk launcher + autostart entry,
                     pironman-ctl and raspap-ctl (root helpers for the Pironman and Wi-Fi AP panels)
install.sh           install / update / uninstall script
tests/               pytest suite
```
