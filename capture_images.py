#!/usr/bin/env python3
"""Capture training images from a USB/V4L2 camera or Pi camera.

Press SPACE to save the current frame, q to quit. Save upright bottles,
sideways bottles, several distances, partial occlusions, empty backgrounds,
and unrelated objects. Annotation is intentionally separate so labels can be
reviewed before training.
"""
from __future__ import annotations

import argparse
import time
from pathlib import Path

import cv2


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default="training/dataset/images/raw")
    parser.add_argument("--device", type=int, default=0)
    parser.add_argument("--width", type=int, default=640)
    parser.add_argument("--height", type=int, default=480)
    args = parser.parse_args()

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    cap = cv2.VideoCapture(args.device, cv2.CAP_V4L2)
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, args.width)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, args.height)
    if not cap.isOpened():
        raise SystemExit(f"Cannot open camera device {args.device}")

    count = len(list(out.glob("*.jpg")))
    try:
        while True:
            ok, frame = cap.read()
            if not ok:
                continue
            view = frame.copy()
            cv2.putText(view, "SPACE save | q quit", (10, 28), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 255), 2)
            cv2.imshow("capture", view)
            key = cv2.waitKey(1) & 0xFF
            if key == ord("q"):
                break
            if key == 32:
                path = out / f"bottle_{int(time.time())}_{count:05d}.jpg"
                cv2.imwrite(str(path), frame, [int(cv2.IMWRITE_JPEG_QUALITY), 92])
                print(path)
                count += 1
    finally:
        cap.release()
        cv2.destroyAllWindows()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
