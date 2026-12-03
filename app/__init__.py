import socket
import time

from flask import Flask, jsonify, render_template, request

from . import system

GUARD_HEADER = "X-Requested-With"
GUARD_VALUE = "rpi-dashboard"


def create_app(power_action=system.run_power_action, uptime_reader=system.read_uptime_seconds):
    app = Flask(__name__)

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
        if request.headers.get(GUARD_HEADER) != GUARD_VALUE:
            return jsonify(error="forbidden"), 403
        power_action(action)
        return jsonify(ok=True, action=action), 202

    @app.post("/api/restart")
    def restart():
        return _power("restart")

    @app.post("/api/shutdown")
    def shutdown():
        return _power("shutdown")

    return app
