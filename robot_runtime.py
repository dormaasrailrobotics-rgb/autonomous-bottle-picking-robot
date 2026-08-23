#!/usr/bin/env python3
from __future__ import annotations

import socket
import threading
import time
from collections import deque
from typing import Any, Optional

from robot_bridge import SerialBridge


def local_ip() -> str:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("8.8.8.8", 80))
            return sock.getsockname()[0]
    except OSError:
        return "127.0.0.1"


class RobotRuntime:
    COMMANDS = {
        "SAFE_IDLE",
        "ENABLE_MANUAL",
        "SEARCH",
        "HOME",
        "PICK",
        "DROP",
        "RESET_FAULT",
        "STOP",
    }

    def __init__(self, hardware_bridge: Optional[SerialBridge] = None) -> None:
        self._lock = threading.RLock()
        self.bridge = hardware_bridge
        self.started_at = time.monotonic()
        self.logs: deque[dict[str, str]] = deque(maxlen=80)
        self.history: deque[dict[str, float]] = deque(maxlen=48)
        self.state = "SAFE_IDLE"
        self.mode = "Safe"
        self.distance_cm = 999.0
        self.battery = 12.7
        self.holding = 0
        self.fault = 0
        self.camera_ok = True
        self.last_command = "NONE"
        self.heartbeat = 0
        self.uptime_s = 0.0
        self.temperature_c = 38.2
        self.target_confidence = 0.0
        self.ip_address = local_ip()
        self.version = "local-runtime-v1"
        self._log("Robot runtime initialized")
        if self.bridge and self.bridge.connected:
            self._log("Hardware bridge connected to Arduino serial")
        else:
            self._log("Using safe local-op mode. Hardware safety remains enforced by the Arduino and E-stop.")

    def _log(self, message: str) -> None:
        self.logs.append({
            "time": time.strftime("%H:%M:%S"),
            "message": message,
        })

    def tick(self) -> None:
        with self._lock:
            now = time.monotonic()
            self.uptime_s = now - self.started_at
            self.heartbeat = int(self.uptime_s * 10) % 100

            if self.bridge is not None and self.bridge.connected:
                telemetry: dict[str, Any] = self.bridge.read_telemetry()
                if telemetry.get("distance_cm") is not None:
                    self.distance_cm = float(telemetry["distance_cm"])
                if telemetry.get("battery") is not None:
                    self.battery = float(telemetry["battery"])
                if telemetry.get("holding") is not None:
                    self.holding = int(telemetry["holding"])
                if telemetry.get("fault") is not None:
                    self.fault = int(telemetry["fault"])
                if telemetry.get("action"):
                    self.state = str(telemetry["action"]) if str(telemetry["action"]) != "IDLE" else self.state
            else:
                base_dist = 52.0 - (self.uptime_s % 40.0) * 0.75
                if self.state in {"SEARCH", "MANUAL_READY", "PICK_WAIT", "DROP_WAIT"}:
                    self.distance_cm = max(12.0, base_dist)
                else:
                    self.distance_cm = 999.0
                self.battery = max(10.5, round(12.9 - ((self.uptime_s * 0.05) % 1.6), 2))

            self.temperature_c = round(36.5 + ((self.uptime_s * 2.1) % 15.0), 1)
            self.target_confidence = round(min(0.99, 0.45 + ((self.uptime_s * 0.11) % 0.45)), 3)
            if self.state in {"SEARCH", "PICK_WAIT", "DROP_WAIT"}:
                self.target_confidence = max(self.target_confidence, 0.68)
            self.history.append({
                "time": time.time(),
                "distance": self.distance_cm,
                "battery": self.battery,
                "temp": self.temperature_c,
            })

    def status(self) -> dict[str, Any]:
        with self._lock:
            return {
                "state": self.state,
                "mode": self.mode,
                "distance_cm": self.distance_cm,
                "battery": self.battery,
                "holding": self.holding,
                "fault": self.fault,
                "camera_ok": self.camera_ok,
                "last_command": self.last_command,
                "heartbeat": self.heartbeat,
                "uptime_s": round(self.uptime_s, 1),
                "temperature_c": self.temperature_c,
                "target_confidence": self.target_confidence,
                "ip_address": self.ip_address,
                "version": self.version,
                "logs": list(self.logs),
                "history": list(self.history),
            }

    def validate_command(self, command: str) -> str:
        normalized = str(command or "").strip().upper()
        if normalized not in self.COMMANDS:
            raise ValueError(f"Unknown command: {command}")
        if self.state == "FAULT_STOP" and normalized not in {"RESET_FAULT", "STOP"}:
            raise PermissionError("Robot is in fault stop; reset fault first")
        return normalized

    def command(self, command: str) -> dict[str, Any]:
        normalized = self.validate_command(command)
        with self._lock:
            self.last_command = normalized
            if normalized == "SAFE_IDLE":
                self.state = "SAFE_IDLE"
                self.mode = "Safe"
                self.holding = 0
                self.fault = 0
            elif normalized == "ENABLE_MANUAL":
                self.state = "MANUAL_READY"
                self.mode = "Manual"
                self.fault = 0
            elif normalized == "SEARCH":
                self.state = "SEARCH"
                self.mode = "Autonomous"
                self.camera_ok = True
            elif normalized == "HOME":
                self.state = "SAFE_IDLE"
                self.mode = "Safe"
            elif normalized == "PICK":
                self.state = "PICK_WAIT"
                self.mode = "Autonomous"
                self.holding = 1
            elif normalized == "DROP":
                self.state = "DROP_WAIT"
                self.mode = "Autonomous"
                self.holding = 0
            elif normalized == "RESET_FAULT":
                self.state = "SAFE_IDLE"
                self.mode = "Safe"
                self.fault = 0
            elif normalized == "STOP":
                self.state = "SAFE_IDLE"
                self.mode = "Safe"
                self.holding = 0
                self.fault = 0

            if self.bridge is not None and self.bridge.connected and normalized in self.bridge.COMMAND_MAP:
                try:
                    self.bridge.send_command(normalized)
                except Exception as exc:  # pragma: no cover - hardware-dependent
                    self._log(f"Hardware command failed: {exc}")
                    self.fault = 1
                    self.state = "FAULT_STOP"
                    return {"ok": False, "command": normalized, "state": self.state, "error": str(exc)}

            self._log(f"Command accepted: {normalized}")
            return {"ok": True, "command": normalized, "state": self.state}

    def run_demo_loop(self) -> None:
        while True:
            self.tick()
            time.sleep(2.0)
