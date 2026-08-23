#!/usr/bin/env python3
from __future__ import annotations

import os
import threading
import time
import logging
from typing import Optional

LOG = logging.getLogger("bottle_robot")

try:
    import serial
    from serial.tools import list_ports
except ImportError:  # pragma: no cover - optional dependency for hardware path
    serial = None
    list_ports = None


class SerialBridge:
    """Minimal Arduino bridge for the Pi-side runtime.

    This is intentionally conservative: it only forwards commands that are clearly
    safe to send to the low-level controller. Mission-level actions stay in the Pi
    runtime and may be mapped to the correct low-level sequence later.
    """

    COMMAND_MAP = {
        "SAFE_IDLE": "STOP",
        "ENABLE_MANUAL": "ENABLE_MANUAL",
        "HOME": "HOME",
        "RESET_FAULT": "RESET_FAULT",
        "STOP": "STOP",
    }

    def __init__(self, port: Optional[str] = None, baud: int = 115200, timeout: float = 0.05) -> None:
        self.port = port or self._find_port()
        self.baud = baud
        self.timeout = timeout
        self.lock = threading.RLock()
        self.connected = False
        self.error: Optional[str] = None
        self.telemetry = {
            "distance_cm": 999.0,
            "fault": 0,
            "holding": 0,
            "base": 90,
            "shoulder": 120,
            "elbow": 80,
            "gripper": 100,
            "battery": 0.0,
            "action": "IDLE",
            "ts": 0.0,
        }
        self.last_ack: Optional[str] = None
        self.last_nak: Optional[str] = None
        self._serial = None

        if serial is None or list_ports is None:
            self.error = "pyserial is not installed"
            return

        if not self.port:
            self.error = "Arduino port not found"
            return

        try:
            self._serial = serial.Serial(self.port, baudrate=self.baud, timeout=self.timeout, write_timeout=0.3)
            time.sleep(1.2)
            self.connected = True
            self._drain_serial()
            self.send_command("PING", timeout=0.8)
        except Exception as exc:  # pragma: no cover - hardware-dependent path
            self.connected = False
            self.error = str(exc)

    @staticmethod
    def _find_port() -> Optional[str]:
        if serial is None or list_ports is None:
            return None
        preferred = ("Arduino", "CH340", "USB Serial", "ttyACM", "ttyUSB")
        for item in list_ports.comports():
            text = f"{item.device} {item.description} {item.manufacturer}".lower()
            if any(token.lower() in text for token in preferred):
                return item.device
        return None

    def _drain_serial(self) -> None:
        if self._serial is None or not self.connected:
            return
        while self._serial.in_waiting:
            line = self._serial.readline()
            if not line:
                break
            self._handle_response(line.decode("ascii", errors="replace").strip())

    def _handle_response(self, response: str) -> None:
        if not response:
            return
        if response.startswith("TEL,"):
            fields = response.split(",")
            try:
                self.telemetry = {
                    "distance_cm": float(fields[1]),
                    "fault": int(fields[2]),
                    "holding": int(fields[3]),
                    "base": int(fields[4]),
                    "shoulder": int(fields[5]),
                    "elbow": int(fields[6]),
                    "gripper": int(fields[7]),
                    "battery": float(fields[8]) if len(fields) >= 9 else 0.0,
                    "action": fields[9] if len(fields) >= 10 else "IDLE",
                    "ts": time.monotonic(),
                }
            except (ValueError, IndexError):
                return
            return
        if response.startswith("ACK,"):
            self.last_ack = response
            return
        if response.startswith("NAK,"):
            self.last_nak = response
            return

    def send_command(self, command: str, timeout: float = 1.0) -> dict[str, object]:
        if not self.connected or self._serial is None:
            raise RuntimeError(f"Arduino serial not connected: {self.error or 'unknown error'}")

        mapped = self.COMMAND_MAP.get(command, command)
        with self.lock:
            self._serial.write((mapped + "\n").encode("ascii"))
            self._serial.flush()
            deadline = time.monotonic() + timeout
            self.last_ack = None
            self.last_nak = None
            while time.monotonic() < deadline:
                self._drain_serial()
                if self.last_ack is not None:
                    return {"ok": True, "response": self.last_ack}
                if self.last_nak is not None:
                    return {"ok": False, "response": self.last_nak}
                time.sleep(0.02)
            raise TimeoutError(f"Arduino did not acknowledge {mapped}")

    def read_telemetry(self) -> dict[str, object]:
        if not self.connected or self._serial is None:
            return dict(self.telemetry)
        self._drain_serial()
        return dict(self.telemetry)

    def close(self) -> None:
        try:
            if self._serial is not None:
                self._serial.close()
        except Exception as exc:  # pragma: no cover - hardware-dependent cleanup
            LOG.debug("Failed to close Arduino serial: %s", exc)
        self.connected = False


if __name__ == "__main__":
    bridge = SerialBridge(port=os.environ.get("ROBOT_PORT"))
    print({"connected": bridge.connected, "error": bridge.error, "telemetry": bridge.read_telemetry()})
    if bridge.connected:
        print(bridge.send_command("PING"))
        bridge.close()
