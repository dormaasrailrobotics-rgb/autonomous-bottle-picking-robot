#!/usr/bin/env python3
import os
import threading

from flask import Flask, jsonify, render_template, request

from robot_runtime import RobotRuntime

app = Flask(
    __name__,
    template_folder="dashboard/templates",
    static_folder="dashboard/static",
)

runtime = RobotRuntime()


@app.route("/")
def index() -> str:
    return render_template("index.html")


@app.route("/api/status")
def api_status():
    return jsonify(runtime.status())


@app.route("/api/command", methods=["POST"])
def api_command():
    payload = request.get_json(silent=True) or {}
    command = str(payload.get("command", "")).strip()
    try:
        result = runtime.command(command)
        return jsonify({"ok": True, **result})
    except (PermissionError, ValueError) as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400


@app.route("/api/telemetry")
def api_telemetry():
    return api_status()


@app.route("/healthz")
def healthz():
    return jsonify({"ok": True, "status": "healthy"})


def _runtime_loop() -> None:
    while True:
        runtime.tick()
        import time
        time.sleep(2.0)


if __name__ == "__main__":
    threading.Thread(target=_runtime_loop, daemon=True).start()
    host = os.environ.get("ROBOT_DASH_HOST", "0.0.0.0")
    port = int(os.environ.get("ROBOT_DASH_PORT", "5000"))
    app.run(host=host, port=port, debug=False, use_reloader=False)
