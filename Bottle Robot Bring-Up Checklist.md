# Bottle Robot Bring-Up Checklist

## Operator rules

Keep the physical emergency-stop within reach. During every first test, lift the drive wheels or use a stand, keep the gripper clear of people, and never bypass the fuse or the emergency-stop. A software stop is not a substitute for removing actuator power.

## Stage 0 — Unpowered inspection

| Check | Pass condition | Result |
|---|---|---|
| Motor shield identity | Board is confirmed as Adafruit V1 or firmware is changed for the actual driver | [ ] |
| Battery polarity | Verified with a multimeter before connection | [ ] |
| Fuse | Fuse is installed close to battery positive | [ ] |
| Servo rail | Separate regulated 5–6 V supply is sized for all servo stall currents | [ ] |
| Grounds | Battery, motor driver, servo supply, Arduino, and sensor grounds are common | [ ] |
| E-stop | Opens actuator power independently of software | [ ] |
| Ultrasonic pins | Trigger=A0 and Echo=A1; no 5 V Echo is connected to a Pi GPIO | [ ] |
| Mechanical stops | No joint can bind through the configured angle range | [ ] |

## Stage 1 — Arduino only

Upload `arduino/bottle_robot.ino` with the drive wheels lifted. Open a serial terminal at 115200 baud and verify `READY,1` plus periodic `TEL,...` lines. Send `PING` and verify `PONG`. Send `STOP`, then test each servo with direct commands in small angle increments. Record safe joint limits in the firmware.

Test each motor group at low power. Confirm the left and right commands produce the intended direction. If a motor is reversed, power down before changing the wiring. Test the ultrasonic sensor against a flat target at 20 cm, 30 cm, 50 cm, and 100 cm. Confirm a drive command is rejected or stopped when the target enters the safety threshold.

## Stage 2 — Pi serial and camera

Install `pi/requirements.txt`. Run the Pi program with `--detector red` while the chassis remains immobilized. Confirm the camera image is stable, the target box tracks the bottle, and `robot_run.csv` records telemetry. Confirm unplugging the Arduino causes the controller to stop rather than continue.

## Stage 3 — Drive calibration

Mark a straight 2 m test lane. Measure the distance traveled in 1 second at low, medium, and high commands. Mark a pivot test with a 90-degree heading target. Repeat clockwise and counter-clockwise with and without the arm payload. Replace the timed route constants only after the result is repeatable.

## Stage 4 — Gripper calibration

Use at least three bottle widths. Record the bounding-box width in pixels at the intended pickup distance and the servo angle that gently contacts the bottle. Enter the measured pairs in `GRIPPER_CALIBRATION`. Confirm the gripper does not crush thin plastic, slip on smooth plastic, or stall at either limit.

Because the supplied hardware has no grasp sensor, treat the first autonomous picks as experiments. Add a contact switch, force sensor, jaw-position sensor, or servo-current monitor and wire its result into Arduino telemetry before unattended use.

## Stage 5 — Vision model training

Collect images with `training/capture_images.py` from the real camera location. Include bottles that vary in color, transparency, shape, orientation, distance, lighting, and occlusion. Include empty backgrounds and distractor objects. Annotate one `bottle` class in YOLO format, split into train/validation sets, run `training/train_bottle.py`, and inspect false positives before deployment.

Start with the red fallback only in a controlled room. Use `--detector yolo --model ...` after the trained model is validated on held-out images and live camera footage.

## Stage 6 — Autonomous gates

| Test | Required result | Result |
|---|---|---|
| Search | Robot rotates in bounded pulses and stops on bottle detection | [ ] |
| Approach | Robot centres the bottle and stops within safe range | [ ] |
| Obstacle | A non-bottle obstacle causes a stop before contact | [ ] |
| Lost target | Robot stops, performs bounded recovery, and eventually faults | [ ] |
| Pick | Gripper command is based on calibrated target size | [ ] |
| Pick failure | Robot does not claim reliable possession without feedback | [ ] |
| Carry route | Robot remains inside a taped safe lane | [ ] |
| Drop | Bottle lands in a wide bin without arm binding | [ ] |
| Pi disconnect | Arduino watchdog stops the chassis | [ ] |
| E-stop | Actuator power is removed immediately | [ ] |

## Stop conditions

Stop testing if a servo buzzes continuously, a motor driver becomes too hot to touch, the Arduino resets during motor operation, telemetry stops, the robot enters a repeated recovery loop, or the gripper contacts a person or hard obstacle. Record the last state and telemetry row from `robot_run.csv` before changing one variable at a time.
