#!/usr/bin/env python3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))


def test_gripper_mapping_is_bounded_and_monotonic():
    import autonomy
    widths = (
        10,
        35,
        55,
        80,
        110,
        145,
        180,
        230,
        400,
    )
    values = [autonomy.gripper_angle(autonomy.Detection(0, 0, w, 100, 0.9, "bottle")) for w in widths]
    assert all(20 <= v <= 160 for v in values)
    assert all(a >= b for a, b in zip(values, values[1:])), values


def test_detection_geometry():
    import autonomy
    d = autonomy.Detection(100, 0, 80, 180, 0.9, "bottle")
    assert d.cx == 140
    assert d.width_px == 80
    assert d.height_px == 180


if __name__ == "__main__":
    test_gripper_mapping_is_bounded_and_monotonic()
    test_detection_geometry()
    print("logic-tests-ok")
