#!/usr/bin/env bash
# Launches Chromium in kiosk mode pointed at the local dashboard.
set -u

if [ -r /etc/default/rpi-dashboard ]; then
  # shellcheck disable=SC1091
  . /etc/default/rpi-dashboard
fi
PORT="${DASHBOARD_PORT:-8080}"
URL="http://localhost:${PORT}/"

for bin in chromium-browser chromium; do
  if command -v "$bin" >/dev/null 2>&1; then
    BROWSER="$bin"
    break
  fi
done
if [ -z "${BROWSER:-}" ]; then
  echo "rpi-dashboard-kiosk: chromium not found" >&2
  exit 1
fi

# Wait up to 60s for the dashboard service to come up.
for _ in $(seq 1 60); do
  curl -fs -o /dev/null "${URL}api/status" && break
  sleep 1
done

# Keep the display awake. When X blanks the screen (default after 10 min), SPI panels driven
# by fbtft stop refreshing, so the dashboard looks frozen instead of turning off.
if [ -n "${DISPLAY:-}" ] && command -v xset >/dev/null 2>&1; then
  xset s off s noblank -dpms || echo "rpi-dashboard-kiosk: xset failed; display may blank" >&2
fi

exec "$BROWSER" \
  --kiosk \
  --window-size=320,240 \
  --window-position=0,0 \
  --noerrdialogs \
  --disable-infobars \
  --disable-session-crashed-bubble \
  --disable-features=Translate \
  --no-first-run \
  --check-for-update-interval=31536000 \
  --overscroll-history-navigation=0 \
  --disable-pinch \
  --password-store=basic \
  "$URL"
