# Robot build audit findings

## User-provided starting files

- `pasted_content.txt`: Arduino sketch using `Servo.h` and the legacy Adafruit `AFMotor.h` library. It drives four DC motors, four servos, and one ultrasonic sensor. Commands are single-character or concatenated angle commands such as `G90`, `B120`, and `P`.
- `pasted_content_2.txt`: Raspberry Pi Python/OpenCV program that detects red contours, steers the base servo and mobile chassis, estimates object size from image area, and invokes Arduino `P`/`Q` sequences.

## Critical code defects and design gaps

1. The Python file contains a syntax error at lines 17–18 (`=====` followed by `=`), so it cannot start as supplied.
2. The vision system detects red blobs, not bottles. It has no bottle-class model, no depth measurement, no camera calibration, and no distinction between a bottle and unrelated red objects.
3. The image-area percentage is not a physical distance or bottle diameter. The current gripper map therefore cannot reliably adapt to real bottle size across distance, perspective, lighting, or camera zoom.
4. The Arduino `smoothMove()`, `setGripper()`, `pickSequence()`, and `dropSequence()` functions block the main loop with long delays. During these operations, serial commands and safety sensing are not serviced continuously.
5. The Arduino ultrasonic reading is only serviced when the Pi sends `Y`; it cannot stop the chassis autonomously when an obstacle appears.
6. `emergency()` only releases the drive motors. It does not detach or safely stop the arm servos, clear pending actions, or latch an emergency state requiring explicit reset.
7. `hasItem` is software-only. There is no grip-force/current/limit-switch/object-presence feedback, so the robot can report a successful pickup when the bottle slipped or the gripper missed.
8. The command protocol has no acknowledgements, sequence IDs, timeouts, checksums, or heartbeat. The Pi assumes actions succeeded based on fixed sleeps.
9. The existing movement is open-loop timed motion. Wheel slip, floor friction, battery voltage, and payload alter the actual travel distance and heading.
10. The code assumes an exact servo geometry and motor wiring that have not been provided. All arm angles and gripper mappings must be calibrated on the real mechanism.
11. The GPIO/electrical design is not specified. Motors and servos need separate appropriately sized power rails with common ground; a 5 V logic interface must protect any Raspberry Pi GPIO pins.
12. The current stack does not define a safe recovery policy for a lost bottle, blocked path, stalled motor, low battery, camera failure, or Arduino disconnect.

## Official documentation facts to carry into the design

- The official Adafruit V1 Motor Shield documentation describes four L293D H-bridges, up to four bidirectional DC motors, and two 5 V hobby-servo connections. It states that each bridge is intended for approximately 0.6 A continuous and 1.2 A peak, and that servo power is taken from the Arduino’s regulated 5 V rail. This means motor stall current and servo load must be measured before using the shield for a loaded arm or heavy chassis.
- The same documentation separates motor power from regulated 5 V logic/servo power and recommends external motor power arrangements. Brownout/noise isolation is therefore part of the build, not an optional refinement.
- Raspberry Pi’s official configuration documentation is the authoritative source to consult for the specific Pi model’s UART configuration. A USB serial connection to the Arduino is preferred for the first implementation because it avoids exposing the Pi’s GPIO UART to 5 V signals and provides a stable device path that can be discovered by udev rules.

## Initial engineering conclusion

The robot should be rewritten around an explicit non-blocking finite-state machine. The Pi should perform bottle perception and high-level planning; the Arduino should own motor/servo timing, watchdogs, ultrasonic collision braking, and low-level acknowledgements. Adaptive gripping should initially use calibrated image geometry plus a mechanical compliant gripper, then be upgraded to a true width or force sensor for reliable closed-loop grasp verification. The system must be brought up in stages: power and emergency stop, drive motors, servos, sensor readings, serial protocol, vision, navigation, and only then autonomous pick/drop tests.

## Perception and camera research findings

- Ultralytics documents Raspberry Pi deployment of small object-detection models and describes NCNN export as a high-performance ARM-oriented option. The design will therefore support a local detector backend with an optional Ultralytics model, while retaining a lightweight OpenCV fallback for initial calibration.
- Raspberry Pi’s current camera documentation centers on the libcamera/rpicam software stack and supports both official camera modules and USB webcams. The Pi program should therefore open Picamera2 when available and fall back to OpenCV/V4L2 for a USB camera.

## Proposed system architecture

| Layer | Responsibility | Default implementation |
|---|---|---|
| Safety hardware | Remove motor power immediately | Physical latching emergency-stop in series with motor/servo power |
| Arduino low level | Motor PWM, servo trajectories, ultrasonic stop, watchdog, command acknowledgement | Arduino + existing AFMotor shield, rewritten as a non-blocking state machine |
| Raspberry Pi perception | Camera acquisition, bottle detection, tracking, size/pose estimate | Picamera2 or USB OpenCV; local YOLO bottle detector with red-contour fallback |
| Raspberry Pi decision layer | Search, approach, align, pickup, verify, carry, drop, recover | Explicit finite-state machine with timeouts and confidence gates |
| Mechanical grasp | Constrain bottle without crushing it | Compliant parallel/finger gripper; calibrated jaw-width mapping |
| Feedback upgrade | Verify that the object is actually held | Recommended micro-switch, force sensor, or servo-current monitor; not present in the supplied code |

## Control loop

The Pi sends short, acknowledged commands rather than long blocking macros. The Arduino reports periodic telemetry: state, ultrasonic distance, servo positions, motor status, fault code, and heartbeat. The Arduino is authoritative for immediate collision braking and timeout handling. The Pi is authoritative for object selection and mission decisions. If serial heartbeats stop, the Arduino stops the chassis and enters a fault state.

## State machine

`SAFE_IDLE -> SEARCH -> APPROACH -> ALIGN -> FINAL_APPROACH -> PREGRASP -> CLOSE_AND_VERIFY -> LIFT -> CARRY -> DROP -> VERIFY_DROP -> SEARCH`

Any state can transition to `FAULT_STOP` on emergency-stop, ultrasonic danger, command timeout, overcurrent/stall feedback, invalid telemetry, or camera/Arduino loss. A `RECOVER` state handles a lost target or failed grasp with bounded reverse/turn actions, never an unlimited autonomous retry loop.
