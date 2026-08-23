#!/usr/bin/env python3
"""Autonomous bottle-picking controller for Raspberry Pi.

The Pi performs perception and mission decisions. The Arduino remains responsible
for low-level actuation, ultrasonic collision braking, servo trajectories, and
watchdog stopping.

Start with --detector red for bench calibration. Use --detector yolo after placing
an Ultralytics model at --model. For a real robot, calibrate all geometry and use
an additional grip sensor before permitting unattended operation.
"""
from __future__ import annotations

import argparse
import csv
import logging
import os
import signal
import time
from collections import deque
from dataclasses import dataclass
from enum import Enum, auto
from typing import Optional, Any, IO, Deque

try:
    import cv2
except ModuleNotFoundError:  # pragma: no cover - optional during headless or unit tests
    cv2 = None

import numpy as np

try:
    import serial
    from serial.tools import list_ports
except ImportError:
    serial = None
    list_ports = None

LOG = logging.getLogger("bottle_robot")

FRAME_WIDTH = 640
FRAME_HEIGHT = 480
CENTER_TOLERANCE_PX = 35
MIN_CONFIDENCE = 0.45
MIN_CONTOUR_AREA = 300

# These are deliberately normalized/camera-specific calibration values.
# TARGET_HEIGHT_PX is the apparent bottle height at the desired pickup distance.
TARGET_HEIGHT_PX = 190
PICK_HEIGHT_TOLERANCE_PX = 22
MAX_APPROACH_HEIGHT_PX = 230
MIN_APPROACH_HEIGHT_PX = 55

# Gripper command angles; replace with a measured jaw-width calibration table.
# Each tuple is (bottle width proxy in pixels, gripper servo angle).
GRIPPER_CALIBRATION = [
    (35, 145), (55, 125), (80, 105), (110, 88),
    (145, 72), (180, 60), (230, 52),
]

ULTRASONIC_STOP_CM = 24.0
HEARTBEAT_PERIOD_S = 0.25
TELEMETRY_STALE_S = 1.5

# Timed route is only a commissioning fallback. Encoders/odometry or a visual
# drop marker are required for repeatable navigation on an unknown floor.
USE_TIMED_DROP_ROUTE = True
BACKUP_BEFORE_TURN_S = 0.75
TURN_TO_DROP_S = 1.65
DRIVE_TO_DROP_S = 3.0


class State(Enum):
    SAFE_IDLE = auto()
    MANUAL_READY = auto()
    SEARCH = auto()
    TARGET_LOCKED = auto()
    APPROACH = auto()
    ALIGN = auto()
    FINAL_APPROACH = auto()
    PREGRASP = auto()
    PICK_WAIT = auto()
    GRASP_VERIFY = auto()
    LIFT = auto()
    CARRY_TO_DROP = auto()
    DROP_WAIT = auto()
    VERIFY_DROP = auto()
    RECOVER = auto()
    FAULT_STOP = auto()
    ESTOP = auto()


@dataclass
class Detection:
    x: int
    y: int
    w: int
    h: int
    confidence: float
    label: str

    @property
    def cx(self) -> float:
        return self.x + self.w / 2.0

    @property
    def offset_px(self) -> float:
        return self.cx - FRAME_WIDTH / 2.0

    @property
    def width_px(self) -> float:
        return float(self.w)

    @property
    def height_px(self) -> float:
        return float(self.h)


@dataclass
class Telemetry:
    distance_cm: float = 999.0
    fault: int = 0
    holding: int = 0
    base: int = 90
    shoulder: int = 120
    elbow: int = 80
    gripper: int = 100
    battery: float = 0.0
    action: str = "IDLE"
    received_at: float = 0.0


class Camera:
    def __init__(self, width: int, height: int):
        self.width = width
        self.height = height
        self.picam: Optional[Any] = None
        self.cap: Optional[Any] = None
        try:
            from picamera2 import Picamera2  # type: ignore
            self.picam = Picamera2()
            config = self.picam.create_preview_configuration(
                main={"size": (width, height), "format": "RGB888"}
            )
            self.picam.configure(config)
            self.picam.start()
            time.sleep(1.0)
            LOG.info("Camera: Picamera2")
        except Exception as exc:
            LOG.info("Picamera2 unavailable (%s); trying V4L2/OpenCV", exc)
            self.picam = None
            for source in (0, "/dev/video0", 1, "/dev/video1"):
                cap = cv2.VideoCapture(source, cv2.CAP_V4L2)
                cap.set(cv2.CAP_PROP_FRAME_WIDTH, width)
                cap.set(cv2.CAP_PROP_FRAME_HEIGHT, height)
                cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
                ok, frame = cap.read()
                if ok and frame is not None and frame.size:
                    self.cap = cap
                    LOG.info("Camera: %s", source)
                    break
                cap.release()
            if self.cap is None:
                raise RuntimeError("No usable camera found")

    def read(self) -> np.ndarray:
        if self.picam is not None:
            rgb = self.picam.capture_array()
            return cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
        if self.cap is None:
            raise RuntimeError("Camera frame read failed")
        ok, frame = self.cap.read()
        if not ok or frame is None:
            raise RuntimeError("Camera frame read failed")
        return frame

    def close(self) -> None:
        if self.picam is not None:
            try:
                self.picam.stop()
            except Exception as exc:
                LOG.debug("Failed to stop Picamera2: %s", exc)
        if self.cap is not None:
            try:
                self.cap.release()
            except Exception as exc:
                LOG.debug("Failed to release OpenCV capture: %s", exc)


class Detector:
    def __init__(self, backend: str, model_path: Optional[str]):
        self.backend = backend
        self.model: Optional[Any] = None
        if backend == "yolo":
            if not model_path or not os.path.exists(model_path):
                raise FileNotFoundError("YOLO mode requires an existing --model path")
            try:
                from ultralytics import YOLO  # type: ignore
                self.model = YOLO(model_path)
                LOG.info("Loaded YOLO model %s", model_path)
            except Exception as exc:
                raise RuntimeError("Install ultralytics or use --detector red") from exc

    def detect(self, frame: np.ndarray) -> Optional[Detection]:
        if self.backend == "yolo":
            return self._detect_yolo(frame)
        return self._detect_red_fallback(frame)

    def _detect_yolo(self, frame: np.ndarray) -> Optional[Detection]:
        model = self.model
        if model is None:
            return None
        results = model.predict(frame, imgsz=416, conf=MIN_CONFIDENCE, verbose=False, max_det=5)
        best = None
        best_score = -1.0
        names = model.names
        for result in results:
            boxes = getattr(result, "boxes", None)
            if boxes is None:
                continue
            for box in boxes:
                cls_id = int(box.cls[0])
                label = str(names[cls_id]).lower()
                # A custom model can use bottle, plastic_bottle, or bottle-like labels.
                if "bottle" not in label:
                    continue
                conf = float(box.conf[0])
                x1, y1, x2, y2 = [int(v) for v in box.xyxy[0].tolist()]
                w, h = max(1, x2 - x1), max(1, y2 - y1)
                score = conf * h
                if score > best_score:
                    best_score = score
                    best = Detection(x1, y1, w, h, conf, label)
        return best

    def _detect_red_fallback(self, frame: np.ndarray) -> Optional[Detection]:
        hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
        mask1 = cv2.inRange(hsv, np.array([0, 60, 35]), np.array([15, 255, 255]))
        mask2 = cv2.inRange(hsv, np.array([160, 60, 35]), np.array([180, 255, 255]))
        mask = cv2.bitwise_or(mask1, mask2)
        kernel = np.ones((5, 5), np.uint8)
        mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel)
        mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel, iterations=2)
        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        best = None
        best_score = -1.0
        for contour in contours:
            area = cv2.contourArea(contour)
            if area < MIN_CONTOUR_AREA:
                continue
            x, y, w, h = cv2.boundingRect(contour)
            if h <= 0 or w <= 0:
                continue
            aspect = h / float(w)
            if aspect < 0.7 or aspect > 8.0:
                continue
            score = area * min(aspect, 4.0)
            if score > best_score:
                best_score = score
                best = Detection(x, y, w, h, 0.70, "red_fallback")
        return best


def gripper_angle(detection: Detection) -> int:
    width = max(GRIPPER_CALIBRATION[0][0], min(detection.width_px, GRIPPER_CALIBRATION[-1][0]))
    for (x0, a0), (x1, a1) in zip(GRIPPER_CALIBRATION, GRIPPER_CALIBRATION[1:]):
        if x0 <= width <= x1:
            ratio = (width - x0) / float(x1 - x0)
            return int(round(a0 + ratio * (a1 - a0)))
    return GRIPPER_CALIBRATION[-1][1]


class ArduinoLink:
    def __init__(self, port: Optional[str], baud: int = 115200):
        if serial is None:
            raise RuntimeError("pyserial is not installed")
        self.port = port or self._find_port()
        self.ser = serial.Serial(self.port, baudrate=baud, timeout=0.02, write_timeout=0.2)
        time.sleep(2.0)
        self.telemetry = Telemetry(received_at=time.monotonic())
        self.last_send = 0.0
        LOG.info("Arduino serial: %s", self.port)

    @staticmethod
    def _parse_telemetry_line(raw: str) -> Optional[Telemetry]:
        try:
            fields = raw.split(",")
            if fields[0] != "TEL" or len(fields) < 8:
                return None
            telemetry = Telemetry(
                distance_cm=float(fields[1]), fault=int(fields[2]), holding=int(fields[3]),
                base=int(fields[4]), shoulder=int(fields[5]), elbow=int(fields[6]),
                gripper=int(fields[7]), received_at=time.monotonic()
            )
            if len(fields) >= 9:
                telemetry.battery = float(fields[8])
            if len(fields) >= 10:
                telemetry.action = fields[9]
            return telemetry
        except (TypeError, ValueError):
            LOG.warning("Bad telemetry: %s", raw)
            return None

    def _find_port(self) -> str:
        preferred = ("Arduino", "CH340", "USB Serial", "ttyACM", "ttyUSB")
        for item in list_ports.comports():
            text = f"{item.device} {item.description} {item.manufacturer}"
            if any(p.lower() in text.lower() for p in preferred):
                return item.device
        raise RuntimeError("Arduino serial port not found; pass --port /dev/ttyACM0")

    def send(self, line: str) -> None:
        self.ser.write((line.rstrip("\n") + "\n").encode("ascii"))
        self.last_send = time.monotonic()

    def drive(self, left: int, right: int) -> None:
        self.send(f"DRIVE,{int(np.clip(left, -255, 255))},{int(np.clip(right, -255, 255))}")

    def stop(self) -> None:
        self.send("STOP")

    def poll(self) -> list[str]:
        replies = []
        while self.ser.in_waiting:
            raw = self.ser.readline().decode("ascii", errors="replace").strip()
            if not raw:
                continue
            replies.append(raw)
            telemetry = self._parse_telemetry_line(raw)
            if telemetry is not None:
                self.telemetry = telemetry
        return replies

    def keepalive(self) -> None:
        if time.monotonic() - self.last_send >= HEARTBEAT_PERIOD_S:
            self.send("PING")

    def close(self) -> None:
        try:
            self.stop()
            time.sleep(0.1)
            self.ser.close()
        except Exception as exc:
            LOG.debug("Failed to close serial port: %s", exc)


class Robot:
    def __init__(self, args: argparse.Namespace):
        self.link = ArduinoLink(args.port)
        if cv2 is None:
            raise RuntimeError("OpenCV is required for camera processing; install requirements.txt")
        self.camera = Camera(FRAME_WIDTH, FRAME_HEIGHT)
        self.detector = Detector(args.detector, args.model)
        self.state = State.SAFE_IDLE
        self.state_started = time.monotonic()
        self.last_detection: Optional[Detection] = None
        self.offset_history: Deque[float] = deque(maxlen=5)
        self.height_history: Deque[float] = deque(maxlen=5)
        self.action_replies: Deque[str] = deque(maxlen=20)
        self.running = True
        self.search_phase = 0
        self.route_step_started = 0.0
        self.recover_count = 0
        self.pick_angle = 90
        self.motion_enabled = bool(getattr(args, "enable", False))
        self.log_writer: Optional[Any] = None
        self.log_file: Optional[IO[str]] = None
        if args.log_csv:
            self.log_file = open(args.log_csv, "a", newline="")
            self.log_writer = csv.writer(self.log_file)
            header = [
                "time",
                "state",
                "distance_cm",
                "fault",
                "holding",
                "detected",
                "cx",
                "h",
                "conf",
            ]
            self.log_writer.writerow(header)
        else:
            self.log_file = None

    def transition(self, state: State) -> None:
        if state != self.state:
            LOG.info("STATE %s -> %s", self.state.name, state.name)
            self.state = state
            self.state_started = time.monotonic()
            self.route_step_started = self.state_started
            if state == State.SEARCH:
                self.offset_history.clear()
                self.height_history.clear()

    def elapsed(self) -> float:
        return time.monotonic() - self.state_started

    def smoothed(self, values: deque[float], value: float) -> float:
        values.append(value)
        return float(sum(values) / len(values))

    def update(self, frame: np.ndarray) -> np.ndarray:
        replies = self.link.poll()
        self.action_replies.extend(replies)
        self.link.keepalive()
        tel = self.link.telemetry

        if tel.fault:
            self.transition(State.FAULT_STOP)
        if time.monotonic() - tel.received_at > TELEMETRY_STALE_S:
            self.transition(State.FAULT_STOP)
        if tel.distance_cm < ULTRASONIC_STOP_CM and self.state in (State.APPROACH, State.CARRY_TO_DROP):
            self.link.stop()
            # Remain in the mission state; when the obstacle clears, the state resumes.

        detection = (
            None
            if self.state in (State.PICK_WAIT, State.CARRY_TO_DROP, State.DROP_WAIT, State.FAULT_STOP)
            else self.detector.detect(frame)
        )
        self.last_detection = detection
        display = frame.copy()
        self.draw_overlay(display, detection, tel)

        if self.state == State.SAFE_IDLE:
            self.link.stop()
            if self.motion_enabled:
                self.link.send("HOME")
                self.transition(State.SEARCH)
            else:
                self.transition(State.MANUAL_READY)
        elif self.state == State.MANUAL_READY:
            self.link.stop()
            if self.motion_enabled:
                self.link.send("HOME")
                self.transition(State.SEARCH)
        elif self.state == State.SEARCH:
            self.do_search(detection)
        elif self.state == State.APPROACH:
            self.do_approach(detection, tel)
        elif self.state == State.PICK_WAIT:
            self.do_pick_wait()
        elif self.state == State.CARRY_TO_DROP:
            self.do_carry_to_drop(tel)
        elif self.state == State.DROP_WAIT:
            self.do_drop_wait()
        elif self.state == State.RECOVER:
            self.do_recover()
        elif self.state == State.FAULT_STOP:
            self.link.stop()
            fault_text = "FAULT STOP: inspect robot, press r to reset"
            cv2.putText(
                display,
                fault_text,
                (10, 55),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.6,
                (0, 0, 255),
                2,
            )

        if self.log_writer:
            row = [
                time.time(),
                self.state.name,
                tel.distance_cm,
                tel.fault,
                tel.holding,
                int(detection is not None),
                detection.cx if detection else "",
                detection.height_px if detection else "",
                detection.confidence if detection else "",
            ]
            self.log_writer.writerow(row)
            if self.log_file:
                self.log_file.flush()
        return display

    def do_search(self, detection: Optional[Detection]) -> None:
        if detection is not None and detection.confidence >= MIN_CONFIDENCE:
            self.link.stop()
            self.transition(State.APPROACH)
            return
        # Short scan pulses prevent the Pi watchdog from expiring and keep motion bounded.
        phase = self.elapsed() % 4.0
        if phase < 1.2:
            self.link.drive(85, -85)
        elif phase < 1.5:
            self.link.stop()
        else:
            self.link.drive(-85, 85)

    def do_approach(self, detection: Optional[Detection], tel: Telemetry) -> None:
        if detection is None:
            self.link.stop()
            self.recover_count += 1
            self.transition(State.RECOVER)
            return
        offset = self.smoothed(self.offset_history, detection.offset_px)
        height = self.smoothed(self.height_history, detection.height_px)
        if tel.distance_cm < ULTRASONIC_STOP_CM:
            self.link.stop()
            if abs(offset) <= CENTER_TOLERANCE_PX and height >= MIN_APPROACH_HEIGHT_PX:
                self.pick_angle = gripper_angle(detection)
                self.link.send(f"PICK,{self.pick_angle}")
                self.transition(State.PICK_WAIT)
            return
        if abs(offset) > CENTER_TOLERANCE_PX:
            # If the sign is reversed on the real chassis, swap these two tuples.
            if offset < 0:
                self.link.drive(-95, 95)
            else:
                self.link.drive(95, -95)
            return
        if height < MIN_APPROACH_HEIGHT_PX:
            self.link.drive(125, 125)
        elif height < TARGET_HEIGHT_PX - PICK_HEIGHT_TOLERANCE_PX:
            self.link.drive(85, 85)
        elif height <= MAX_APPROACH_HEIGHT_PX:
            self.link.stop()
            self.pick_angle = gripper_angle(detection)
            self.link.send(f"PICK,{self.pick_angle}")
            self.transition(State.PICK_WAIT)
        else:
            self.link.drive(-65, -65)

    def do_pick_wait(self) -> None:
        self.link.stop()
        if "DONE,PICK" in self.action_replies:
            self.action_replies.clear()
            if self.link.telemetry.holding:
                self.recover_count = 0
                self.transition(State.CARRY_TO_DROP)
            else:
                LOG.warning("Pick action completed without holding feedback")
                self.transition(State.RECOVER)
        elif self.elapsed() > 8.0:
            LOG.error("Pick timed out")
            self.transition(State.RECOVER)

    def do_carry_to_drop(self, tel: Telemetry) -> None:
        if tel.distance_cm < ULTRASONIC_STOP_CM:
            self.link.stop()
            return
        if not USE_TIMED_DROP_ROUTE:
            self.link.stop()
            return
        # Commissioning route: back away, timed pivot, drive toward a fixed drop bin.
        # This is intentionally explicit and bounded, not SLAM/navigation.
        t = self.elapsed()
        if t < BACKUP_BEFORE_TURN_S:
            self.link.drive(-85, -85)
        elif t < BACKUP_BEFORE_TURN_S + TURN_TO_DROP_S:
            self.link.drive(100, -100)
        elif t < BACKUP_BEFORE_TURN_S + TURN_TO_DROP_S + DRIVE_TO_DROP_S:
            self.link.drive(90, 90)
        else:
            self.link.stop()
            self.link.send("DROP")
            self.transition(State.DROP_WAIT)

    def do_drop_wait(self) -> None:
        self.link.stop()
        if "DONE,DROP" in self.action_replies:
            self.action_replies.clear()
            self.transition(State.SEARCH)
        elif self.elapsed() > 8.0:
            LOG.error("Drop timed out")
            self.transition(State.FAULT_STOP)

    def do_recover(self) -> None:
        t = self.elapsed()
        if t < 0.5:
            self.link.stop()
        elif t < 1.4:
            self.link.drive(-70, -70)
        elif t < 2.1:
            self.link.drive(-80, 80)
        else:
            self.link.stop()
            if self.recover_count >= 3:
                self.transition(State.FAULT_STOP)
            else:
                self.transition(State.SEARCH)

    def draw_overlay(self, image: np.ndarray, detection: Optional[Detection], tel: Telemetry) -> None:
        if detection:
            cv2.rectangle(
                image,
                (detection.x, detection.y),
                (detection.x + detection.w, detection.y + detection.h),
                (0, 255, 0),
                2,
            )
            label_text = f"{detection.label} {detection.confidence:.2f} h={detection.h}px"
            cv2.putText(
                image,
                label_text,
                (detection.x, max(20, detection.y - 8)),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.55,
                (0, 255, 0),
                2,
            )
        cv2.line(
            image,
            (FRAME_WIDTH // 2, 0),
            (FRAME_WIDTH // 2, FRAME_HEIGHT),
            (255, 255, 255),
            1,
        )
        state_text = f"STATE {self.state.name}  d={tel.distance_cm:.1f}cm hold={tel.holding}"
        cv2.putText(
            image,
            state_text,
            (8, 22),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.55,
            (255, 255, 0),
            2,
        )
        help_text = "q quit | e enable | s stop | r reset fault"
        cv2.putText(
            image,
            help_text,
            (8, FRAME_HEIGHT - 10),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.5,
            (255, 255, 255),
            1,
        )

    def reset_fault(self) -> None:
        self.link.send("RESET_FAULT")
        self.link.send("HOME")
        self.recover_count = 0
        self.transition(State.SEARCH)

    def close(self) -> None:
        try:
            self.link.stop()
            self.link.close()
        finally:
            self.camera.close()
            if self.log_file:
                self.log_file.close()


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", help="Arduino port, e.g. /dev/ttyACM0")
    parser.add_argument("--detector", choices=("red", "yolo"), default="red")
    parser.add_argument("--model", help="YOLO .pt or exported model directory")
    parser.add_argument("--log-csv", default="robot_run.csv")
    parser.add_argument("--headless", action="store_true")
    parser.add_argument(
        "--enable",
        action="store_true",
        help="Require explicit operator action before enabling autonomous motion",
    )
    return parser.parse_args()


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    args = parse_args()
    robot = None

    def stop_handler(signum, frame):
        if robot:
            robot.running = False

    signal.signal(signal.SIGINT, stop_handler)
    signal.signal(signal.SIGTERM, stop_handler)
    try:
        robot = Robot(args)
        while robot.running:
            frame = robot.camera.read()
            display = robot.update(frame)
            if not args.headless:
                cv2.imshow("Bottle Robot", display)
                key = cv2.waitKey(1) & 0xFF
                if key == ord("q"):
                    robot.running = False
                elif key == ord("e"):
                    robot.motion_enabled = True
                    if robot.state in (State.SAFE_IDLE, State.MANUAL_READY):
                        robot.transition(State.SEARCH)
                elif key == ord("s"):
                    robot.motion_enabled = False
                    robot.link.stop()
                    robot.transition(State.SAFE_IDLE)
                elif key == ord("r"):
                    robot.motion_enabled = False
                    robot.reset_fault()
    except Exception:
        LOG.exception("Fatal robot error; stopping motors")
        return 2
    finally:
        if robot:
            robot.close()
        cv2.destroyAllWindows()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
