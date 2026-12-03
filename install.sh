#!/usr/bin/env bash
# Install, update or uninstall the rpi-touchscreen-dashboard daemon.
# Run from the repository root:  sudo ./install.sh [--kiosk] [--user NAME] [--uninstall]
set -euo pipefail

APP_NAME="rpi-dashboard"
SERVICE_USER="rpi-dashboard"
INSTALL_DIR="/opt/rpi-dashboard"
SERVICE_FILE="/etc/systemd/system/${APP_NAME}.service"
SUDOERS_FILE="/etc/sudoers.d/${APP_NAME}"
ENV_FILE="/etc/default/${APP_NAME}"
AUTOSTART_NAME="${APP_NAME}-kiosk.desktop"

SRC_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

KIOSK=0
UNINSTALL=0
KIOSK_USER="${SUDO_USER:-}"

usage() {
  cat <<EOF
Usage: sudo $0 [options]

Installs or updates the ${APP_NAME} service. Safe to re-run.

Options:
  --kiosk          Also install Chromium and autostart it in kiosk mode on desktop login
  --user NAME      Desktop user for --kiosk (default: the user who invoked sudo)
  --uninstall      Remove the service, sudoers rule, install dir and kiosk autostart
  -h, --help       Show this help
EOF
}

log() { printf '\033[1;32m==>\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33m==>\033[0m %s\n' "$*" >&2; }
die() { printf '\033[1;31mError:\033[0m %s\n' "$*" >&2; exit 1; }

while [ $# -gt 0 ]; do
  case "$1" in
    --kiosk) KIOSK=1 ;;
    --user) [ $# -ge 2 ] || die "--user requires a value"; KIOSK_USER="$2"; shift ;;
    --uninstall) UNINSTALL=1 ;;
    -h|--help) usage; exit 0 ;;
    *) usage >&2; die "unknown option: $1" ;;
  esac
  shift
done

[ "$(id -u)" -eq 0 ] || die "must be run as root (use sudo)"

user_home() { getent passwd "$1" | cut -d: -f6; }

apt_install() {
  local missing=()
  for pkg in "$@"; do
    dpkg -s "$pkg" >/dev/null 2>&1 || missing+=("$pkg")
  done
  if [ ${#missing[@]} -gt 0 ]; then
    log "Installing packages: ${missing[*]}"
    apt-get update -qq
    DEBIAN_FRONTEND=noninteractive apt-get install -y -qq "${missing[@]}"
  fi
}

has_apt_candidate() {
  local candidate
  candidate="$(apt-cache policy "$1" 2>/dev/null | awk '/Candidate:/ {print $2}')"
  [ -n "$candidate" ] && [ "$candidate" != "(none)" ]
}

do_uninstall() {
  log "Stopping and disabling service"
  systemctl disable --now "${APP_NAME}.service" 2>/dev/null || true
  rm -f "$SERVICE_FILE" "$SUDOERS_FILE"
  systemctl daemon-reload
  log "Removing ${INSTALL_DIR} and ${ENV_FILE}"
  rm -rf "$INSTALL_DIR" "$ENV_FILE"
  log "Removing kiosk autostart entries"
  getent passwd | cut -d: -f6 | while read -r home; do
    rm -f "${home}/.config/autostart/${AUTOSTART_NAME}" 2>/dev/null || true
  done
  if id "$SERVICE_USER" >/dev/null 2>&1; then
    log "Removing system user ${SERVICE_USER}"
    userdel "$SERVICE_USER" || warn "could not remove user ${SERVICE_USER}"
  fi
  log "Uninstalled."
}

install_kiosk() {
  [ -n "$KIOSK_USER" ] || die "--kiosk needs a desktop user; pass --user NAME"
  id "$KIOSK_USER" >/dev/null 2>&1 || die "user '${KIOSK_USER}' does not exist"
  if ! command -v chromium-browser >/dev/null 2>&1 && ! command -v chromium >/dev/null 2>&1; then
    local pkg=""
    apt-get update -qq
    for candidate in chromium chromium-browser; do
      if has_apt_candidate "$candidate"; then pkg="$candidate"; break; fi
    done
    [ -n "$pkg" ] || die "no installable chromium package found (tried chromium, chromium-browser)"
    apt_install "$pkg"
  fi
  # xset: kiosk.sh uses it to stop X from blanking (and freezing) the display.
  apt_install x11-xserver-utils
  local home autostart_dir
  home="$(user_home "$KIOSK_USER")"
  autostart_dir="${home}/.config/autostart"
  log "Installing kiosk autostart for ${KIOSK_USER} (${autostart_dir})"
  install -d -o "$KIOSK_USER" -g "$(id -gn "$KIOSK_USER")" "${home}/.config" "$autostart_dir"
  install -m 0644 -o "$KIOSK_USER" -g "$(id -gn "$KIOSK_USER")" \
    "${SRC_DIR}/deploy/${AUTOSTART_NAME}" "${autostart_dir}/${AUTOSTART_NAME}"
}

health_check() {
  local port
  # shellcheck disable=SC1090
  port="$(. "$ENV_FILE" 2>/dev/null; echo "${DASHBOARD_PORT:-8080}")"
  log "Waiting for dashboard on port ${port}"
  for _ in $(seq 1 30); do
    if curl -fs "http://127.0.0.1:${port}/api/status"; then
      echo
      log "Dashboard is up: http://localhost:${port}/"
      return 0
    fi
    sleep 1
  done
  warn "Dashboard did not respond. Check: journalctl -u ${APP_NAME} -e"
  return 1
}

do_install() {
  [ -f "${SRC_DIR}/app/__init__.py" ] || die "run this script from the repository checkout"

  apt_install python3 python3-venv curl sudo

  if ! id "$SERVICE_USER" >/dev/null 2>&1; then
    log "Creating system user ${SERVICE_USER}"
    useradd --system --no-create-home --home-dir "$INSTALL_DIR" --shell /usr/sbin/nologin "$SERVICE_USER"
  fi

  log "Copying application to ${INSTALL_DIR}"
  install -d -m 0755 "$INSTALL_DIR"
  rm -rf "${INSTALL_DIR}/app"
  cp -r "${SRC_DIR}/app" "${INSTALL_DIR}/app"
  find "${INSTALL_DIR}/app" -name '__pycache__' -type d -prune -exec rm -rf {} +
  install -m 0644 "${SRC_DIR}/requirements.txt" "${INSTALL_DIR}/requirements.txt"
  install -m 0755 "${SRC_DIR}/deploy/kiosk.sh" "${INSTALL_DIR}/kiosk.sh"
  install -m 0755 -o root -g root "${SRC_DIR}/deploy/pironman-ctl" "${INSTALL_DIR}/pironman-ctl"
  install -m 0755 -o root -g root "${SRC_DIR}/deploy/raspap-ctl" "${INSTALL_DIR}/raspap-ctl"
  chown -R root:root "${INSTALL_DIR}/app"
  chmod -R a+rX "${INSTALL_DIR}/app"

  if [ ! -x "${INSTALL_DIR}/venv/bin/python" ]; then
    log "Creating virtualenv"
    python3 -m venv "${INSTALL_DIR}/venv"
  fi
  log "Installing Python dependencies"
  "${INSTALL_DIR}/venv/bin/pip" install --quiet --disable-pip-version-check -r "${INSTALL_DIR}/requirements.txt"

  if [ ! -f "$ENV_FILE" ]; then
    log "Installing default config ${ENV_FILE}"
    install -m 0644 "${SRC_DIR}/deploy/${APP_NAME}.env" "$ENV_FILE"
  else
    log "Keeping existing config ${ENV_FILE}"
  fi

  log "Installing sudoers rule ${SUDOERS_FILE}"
  local tmp
  tmp="$(mktemp)"
  cp "${SRC_DIR}/deploy/${APP_NAME}.sudoers" "$tmp"
  visudo -cf "$tmp" >/dev/null || { rm -f "$tmp"; die "sudoers file failed validation"; }
  install -m 0440 -o root -g root "$tmp" "$SUDOERS_FILE"
  rm -f "$tmp"

  log "Installing systemd unit"
  install -m 0644 "${SRC_DIR}/deploy/${APP_NAME}.service" "$SERVICE_FILE"
  systemctl daemon-reload
  systemctl enable "${APP_NAME}.service" >/dev/null
  systemctl restart "${APP_NAME}.service"

  if [ "$KIOSK" -eq 1 ]; then
    install_kiosk
  fi

  health_check
}

if [ "$UNINSTALL" -eq 1 ]; then
  do_uninstall
else
  do_install
fi
