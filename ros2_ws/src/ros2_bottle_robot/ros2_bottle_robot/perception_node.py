#!/usr/bin/env python3
"""Minimal ROS2 perception node scaffold for the bottle robot.

This file is intentionally small: it publishes a heartbeat message and logs
status so the package has a working entry-point for local testing and CI.
"""
from __future__ import annotations

import logging

try:
    import rclpy
    from rclpy.node import Node
    from std_msgs.msg import String
except Exception:  # pragma: no cover - optional in non-ROS environments
    rclpy = None
    Node = object
    String = None

LOG = logging.getLogger("ros2_bottle_robot.perception")


from typing import Type


class PerceptionNodeBase:
    """Base implementation providing the minimal interface used by callers.

    This base class exists so type-checkers see a single PerceptionNode name.
    """

    def __init__(self, *args: object, **kwargs: object) -> None:
        # Accept arbitrary args for compatibility with rclpy's Node.__init__ signature
        LOG.info("PerceptionNode running in stub/base mode")

    def _on_timer(self) -> None:
        return

    def destroy_node(self) -> None:
        """No-op destroy for stub nodes so callers can always call destroy_node()."""
        return


# Default binding so name has a consistent type for type-checkers
PerceptionNode: Type[PerceptionNodeBase] = PerceptionNodeBase

if rclpy is not None:
    class _PerceptionNode(Node, PerceptionNodeBase):
        def __init__(self) -> None:
            super().__init__("perception_node")
            self.publisher_ = self.create_publisher(String, "/bottle_robot/heartbeat", 10)
            self.timer = self.create_timer(1.0, self._on_timer)
            LOG.info("PerceptionNode initialized")

        def _on_timer(self) -> None:
            msg = String()
            msg.data = "alive"
            self.publisher_.publish(msg)
            self.get_logger().debug("Published heartbeat")

    PerceptionNode = _PerceptionNode
else:
    PerceptionNode = PerceptionNodeBase


def main() -> int:
    logging.basicConfig(level=logging.INFO)
    if rclpy is None:
        LOG.info("ROS2 not installed; perception_node will not start a real node")
        return 0
    rclpy.init()
    node = PerceptionNode()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        try:
            node.destroy_node()
        except Exception:
            pass
        rclpy.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
