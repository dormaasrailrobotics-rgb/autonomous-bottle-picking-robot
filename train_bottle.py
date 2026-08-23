#!/usr/bin/env python3
"""Train a bottle detector from a YOLO-format dataset.

Expected directory:
  dataset/
    images/train, images/val
    labels/train, labels/val
    data.yaml

For real deployment, collect bottles in the actual room, lighting, camera
height, rotations, partial occlusions, and empty-background scenes. Include a
negative/background set so the model learns not to trigger on unrelated objects.
"""
from __future__ import annotations

import argparse
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", required=True, help="Path to YOLO data.yaml")
    parser.add_argument("--model", default="yolo11n.pt", help="Starting pretrained model")
    parser.add_argument("--epochs", type=int, default=80)
    parser.add_argument("--imgsz", type=int, default=416)
    parser.add_argument("--device", default="cpu", help="cpu, 0, or another Ultralytics device")
    parser.add_argument("--name", default="bottle_robot")
    args = parser.parse_args()

    try:
        from ultralytics import YOLO
    except ImportError as exc:
        raise SystemExit("Install the training dependency with: pip install ultralytics") from exc

    data = Path(args.data).expanduser().resolve()
    if not data.exists():
        raise SystemExit(f"Dataset config not found: {data}")

    model = YOLO(args.model)
    model.train(
        data=str(data),
        epochs=args.epochs,
        imgsz=args.imgsz,
        device=args.device,
        project="runs",
        name=args.name,
        patience=20,
        cache=False,
        plots=True,
    )
    metrics = model.val(data=str(data), imgsz=args.imgsz, device=args.device)
    print("Validation complete:", metrics)
    print("Copy the best weights into the Pi deployment directory, then run:")
    print("  python3 pi/autonomy.py --detector yolo --model path/to/best.pt")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
