# Engineering report

## Current architecture

The repository currently contains a mixed prototype stack:

- Raspberry Pi controller logic in [autonomy.py](./autonomy.py): camera acquisition, red-object fallback detection, differential-drive control, bounded mission states, and Arduino serial heartbeat/telemetry handling.
- Arduino firmware in [bottle_robot.ino](./bottle_robot.ino): low-level motor/servo control, ultrasonic obstacle braking, serial parsing, and watchdog behavior.
- ROS2 scaffolding under [ros2_ws/src/ros2_bottle_robot](./ros2_ws/src/ros2_bottle_robot): a package skeleton, indicating a planned modular ROS2 architecture.
- Training helpers in [capture_images.py](./capture_images.py) and [train_bottle.py](./train_bottle.py): image capture and optional YOLO training flow.

The intended design is Pi-driven perception and mission control with Arduino-managed safety and low-level actuation; this split matches the safety requirement but the implementation is still a prototype rather than a validated deployment system.

## Detected bugs and gaps

- The repository still contains conflicting assumptions about filesystem layout and naming: the prompt references `arduino/bottle_robot.ino` and `pi/autonomy.py`, while the actual workspace currently uses `bottle_robot.ino` and `autonomy.py` at the project root.
- The Python controller still relies on image geometry as a proxy for bottle size without a calibrated depth model; this is not a valid physical diameter estimate unless the camera geometry and bottle distance are known.
- The Arduino code mostly uses a non-blocking state machine, but the gripper logic still treats a close command as verified possession without measured grip feedback.
- The current search/approach logic does not include independent obstacle validation beyond the ultrasonic sensor and does not bound all recoveries with explicit operator reset loops.
- The project assumes a specific hardware stack (V1 shield, Uno/Nano, HC-SR04, four small motors) without confirmed documentation for the actual robot build.
- There is no evidence yet of a verified operator checklist sign-off, a defined emergency-stop electrical diagram, or a measured battery/servo-power design.

## Missing hardware information

Before final deployment, the following must be confirmed by the operator:

- Arduino model and exact shield revision.
- Motor voltage/current ratings and actual wheel layout (left/right drive assignment).
- Servo model, stall current, and recommended supply rail.
- Battery type, fuse rating, and power distribution scheme.
- Camera model and mounting distance to the workspace.
- Gripper mechanism and whether contact or force feedback is implemented.
- Wiring photographs and actual pin map for the assembled robot.
- Physical emergency-stop wiring and whether it interrupts actuator power directly.

## Safety risks

- A web or AI command cannot bypass the low-level safety layer, but the current project still needs explicit guard rails: command validation, serial timeout handling, stale-telemetry shutdown, and bounded recovery.
- The current gripper can close on a bottle without proving the bottle is actually held.
- Timed drive routes are unsafe for autonomous behavior on a real floor without odometry or a fixed visual guide.
- Motor and servo power rails need physical isolation and common grounding to prevent resets or brownouts during motion.
- The ultrasonic range is useful for collision avoidance, but it is not a complete obstacle model and cannot replace a physical bumper or additional sensing in a cluttered environment.

## Test status

The Python logic tests have been started but the local environment has not yet had the project dependencies installed. The existing Python test subset checks gripper mapping bounds and detection geometry; it is a useful smoke test, but it is not a substitute for hardware validation.

## Staged implementation plan

1. Stabilize the safety envelope and protocol
   - Keep Arduino watchdog behavior, command acknowledgements, and serial timeout checks.
   - Require explicit operator enable before autonomous motion.
2. Harden perception and tracking
   - Keep the red fallback for bench calibration and add a local model path for YOLO or equivalent detection.
   - Add multi-frame stability and confidence gating before a target is considered valid.
3. Improve motion and obstacle handling
   - Add bounded recoveries and explicit fault states.
   - Treat timed moves as commissioning-only, not as final deployment navigation.
4. Add gripper verification
   - Use calibrated width, contact switch, or force/current feedback before claiming a successful grasp.
5. Validate on hardware in stages
   - Power/instrumentation checks, then wheel tests, then servo tests, then camera tests, then autonomous pick/drop in a controlled safe lane.

This report intentionally keeps the design conservative and makes the actual build status explicit: the code is prototype-level and not ready for unattended operation without verified hardware measurements and staged test validation.
