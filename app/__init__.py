import io
import socket
import time

import segno
from flask import Flask, Response, jsonify, render_template, request

from . import pironman, raspap, system

GUARD_HEADER = "X-Requested-With"
GUARD_VALUE = "rpi-dashboard"
RASPAP_SERVICES = ("hostapd", "dnsmasq")


def create_app(
    power_action=system.run_power_action,
    uptime_reader=system.read_uptime_seconds,
    pironman_runner=pironman.run_ctl,
    raspap_reader=None,
    raspap_runner=raspap.run_ctl,
):
    app = Flask(__name__)
    if raspap_reader is None:
        raspap_reader = raspap.Reader()

    def _guarded():
        return request.headers.get(GUARD_HEADER) == GUARD_VALUE

    @app.get("/")
    def index():
        return render_template("index.html", hostname=socket.gethostname())

    @app.get("/api/status")
    def status():
        uptime = uptime_reader()
        return jsonify(
            uptime_seconds=uptime,
            uptime_human=system.format_uptime(uptime),
            hostname=socket.gethostname(),
            server_time=int(time.time()),
            raspap=raspap_reader.summary(),
        )

    def _power(action):
        if not _guarded():
            return jsonify(error="forbidden"), 403
        power_action(action)
        return jsonify(ok=True, action=action), 202

    @app.post("/api/restart")
    def restart():
        return _power("restart")

    @app.post("/api/shutdown")
    def shutdown():
        return _power("shutdown")

    @app.get("/api/pironman")
    def pironman_status():
        return jsonify(pironman.status(pironman_runner))

    def _pironman_call(*args):
        if not _guarded():
            return jsonify(error="forbidden"), 403
        try:
            return jsonify(pironman_runner(*args))
        except pironman.PironmanError as e:
            return jsonify(error=str(e)), e.status_code

    @app.post("/api/pironman/restart")
    def pironman_restart():
        return _pironman_call("restart")

    @app.post("/api/pironman/set")
    def pironman_set():
        body = request.get_json(silent=True) or {}
        key, value = body.get("key"), body.get("value")
        if not isinstance(key, str) or not isinstance(value, (str, int, bool)):
            return jsonify(error="expected JSON {key, value}"), 400
        if isinstance(value, bool):
            value = "on" if value else "off"
        return _pironman_call("set", key, str(value))

    @app.get("/api/raspap")
    def raspap_status():
        return jsonify(raspap_reader.details())

    @app.get("/api/raspap/qr.svg")
    def raspap_qr():
        payload = raspap_reader.qr_payload()
        if payload is None:
            return jsonify(error="no access point configured"), 404
        buf = io.BytesIO()
        segno.make(payload, error="m").save(
            buf, kind="svg", border=2, dark="#000", light="#fff", omitsize=True, xmldecl=False)
        # The QR code encodes the Wi-Fi passphrase: never cache it.
        return Response(buf.getvalue(), mimetype="image/svg+xml",
                        headers={"Cache-Control": "no-store"})

    @app.post("/api/raspap/restart/<service>")
    def raspap_restart(service):
        if not _guarded():
            return jsonify(error="forbidden"), 403
        if service not in RASPAP_SERVICES:
            return jsonify(error=f"unknown service {service!r}"), 400
        try:
            return jsonify(raspap_runner("restart", service))
        except raspap.RaspAPError as e:
            return jsonify(error=str(e)), e.status_code

    return app
