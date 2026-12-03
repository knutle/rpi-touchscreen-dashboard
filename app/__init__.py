import socket
import time

from flask import Flask, jsonify, render_template, request

from . import pironman, system

GUARD_HEADER = "X-Requested-With"
GUARD_VALUE = "rpi-dashboard"


def create_app(
    power_action=system.run_power_action,
    uptime_reader=system.read_uptime_seconds,
    pironman_runner=pironman.run_ctl,
):
    app = Flask(__name__)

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

    return app
