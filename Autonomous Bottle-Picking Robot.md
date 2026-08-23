# Autonomous Bottle-Picking Robot

**Author:** Manus AI  
**Target platform:** Raspberry Pi + Arduino Uno/Nano + Adafruit Motor Shield V1 + camera + ultrasonic sensor + 4-wheel drive + servo arm

## What this package does

This package turns the supplied red-object prototype into a safer autonomous control stack. The Raspberry Pi performs camera perception and high-level decisions. The Arduino performs real-time motor and servo control, ultrasonic collision braking, serial watchdog stopping, and telemetry. The system can search for a bottle, approach while centring the camera target, calculate a calibrated gripper command, execute a pick action, follow a bounded drop route, and recover from a lost target.

It is **not yet safe to run unattended**. The arm geometry, motor directions, servo limits, wheel timing, battery capacity, gripper calibration, and drop route must be measured on the actual robot. No software can guarantee “perfect” physical operation without those measurements and without closed-loop sensors on the mechanism.

## The supplied code audit

The original Pi file has a syntax error at the configuration header, detects only red blobs rather than bottles, and estimates size from image area. Image area is not a physical bottle width unless the camera geometry and target distance are calibrated. The original Arduino file blocks inside long servo-motion and pick/drop routines, polls the ultrasonic sensor only when commanded, has no heartbeat or acknowledgement protocol, and treats a commanded close as proof that the bottle was captured.

The new design addresses these problems with a line-based serial protocol, non-blocking Arduino actions, a latched Arduino watchdog fault, continuous ultrasonic monitoring, bounded Pi state transitions, optional YOLO bottle detection, a red fallback detector for bench calibration, CSV telemetry logging, and explicit recovery states.

## Hardware assumptions and required upgrades

| Subsystem | Minimum assumed hardware | Engineering requirement |
|---|---|---|
| Controller | Raspberry Pi 4/5 or equivalent | Use Raspberry Pi OS 64-bit; a Pi 5 or accelerator is preferable for local neural inference |
| Low-level controller | Arduino Uno/Nano compatible board | Must expose USB serial and have enough 5 V current for the chosen servos only if an external servo rail is not installed |
| Motor driver | Adafruit Motor Shield V1 with `AFMotor.h` | Confirm the board is V1; the V2 board requires a different library and driver implementation |
| Drive | Four small geared DC motors | Measure running and stall current; the V1 shield is specified around 0.6 A per bridge continuous and 1.2 A peak [1] |
| Arm | Shoulder, elbow, base, and gripper servos | Use a separate regulated 5–6 V servo supply sized for the combined stall current |
| Camera | Raspberry Pi camera module or USB webcam | Use Picamera2/libcamera for an official module, or OpenCV/V4L2 for a USB webcam [2] |
| Range sensor | HC-SR04-style sensor connected to Arduino A0/A1 | Keep the Echo connection on the Arduino; do not connect a 5 V Echo signal directly to a Pi GPIO |
| Safety | Latching emergency-stop, fuse, master power switch | The emergency-stop must remove actuator power independently of software |
| Gripper feedback | Recommended: microswitch, force sensor, or servo-current monitor | Required before unattended operation; the current sketch only knows that a close command completed |
| Navigation feedback | Recommended: wheel encoders and a visible drop marker/AprilTag | Required for repeatable navigation beyond a small, pre-calibrated indoor route |

The V1 shield documentation states that it uses L293D H-bridges, supports up to four bidirectional DC motors, and provides two hobby-servo connections. It also states that the motor supply is separate from the regulated 5 V rail and warns that the servo connectors are powered from the Arduino’s regulated 5 V unless modified for an external supply [1]. Do not run an arm with high-current servos from the Arduino 5 V regulator.

## Wiring plan

The supplied code used D11 and D7 for the ultrasonic sensor. That is unsafe for the V1 shield because the shield uses multiple digital pins for its motor and latch interface. The new firmware moves the ultrasonic pins to analog header pins used as digital I/O.

| Signal | Arduino connection | Notes |
|---|---|---|
| Shoulder servo signal | D2 | Servo power from external 5–6 V rail; common ground with Arduino |
| Elbow servo signal | D13 | Confirm the physical shield does not obstruct or repurpose this pin on the installed board |
| Gripper servo signal | D10 | V1 servo header is commonly used here; confirm the installed shield revision |
| Base servo signal | D9 | V1 servo header is commonly used here; confirm the installed shield revision |
| Ultrasonic Trigger | A0 | Arduino output |
| Ultrasonic Echo | A1 | Arduino input; keep sensor ground common |
| Motor 1–4 | M1–M4 | Verify each wheel direction and left/right assignment during calibration |
| Arduino ↔ Pi | USB cable | Preferred first implementation; use `/dev/serial/by-id/` rather than a fragile tty number |
| Emergency stop | In series with actuator power | It must stop motors and servos even if the Pi or Arduino crashes |

Use a star-style ground arrangement: battery negative, motor-driver ground, servo-supply ground, Arduino ground, and sensor ground must meet at a low-impedance common point. Keep motor wiring physically away from camera and serial wiring. Add a fuse near the battery. A small rectangular 9 V battery is not an appropriate high-current drive source; choose a battery and regulator based on measured motor and servo stall current.

## Software architecture

The Pi code is in `pi/autonomy.py`. The Arduino code is in `arduino/bottle_robot.ino`. The training helper is in `training/train_bottle.py`.

> **Decision split:** The Pi decides *what object to pursue and what mission state to enter*. The Arduino decides *how to actuate safely and when to stop immediately*.

The Pi state machine is:

`SAFE_IDLE → SEARCH → APPROACH → PICK_WAIT → CARRY_TO_DROP → DROP_WAIT → SEARCH`

A lost target enters `RECOVER`. A serial timeout, Arduino fault telemetry, or stale telemetry enters `FAULT_STOP`. The Arduino independently stops the drive if its ultrasonic measurement is below the configured safety threshold while the drive is commanded, and it stops the drive if the Pi heartbeat disappears.

The current drop behavior is intentionally a **bounded commissioning route**: reverse for a calibrated duration, pivot for a calibrated duration, drive toward a fixed bin for a calibrated duration, and execute `DROP`. This is not general navigation. Replace it with encoder odometry, a visual fiducial/AprilTag drop station, or a mapped navigation stack before using the robot in an unknown environment.

## Arduino serial protocol

Each line is terminated by a newline.

| Command | Meaning |
|---|---|
| `PING` | Heartbeat request; Arduino returns `PONG` |
| `DRIVE,left,right` | Differential drive, each value from -255 to 255 |
| `STOP` | Stop drive, cancel action, clear software emergency latch |
| `RESET_FAULT` | Clear software fault after the robot has been inspected |
| `HOME` | Non-blocking arm homing action |
| `PICK,angle` | Non-blocking pick action using the calibrated gripper angle |
| `DROP` | Non-blocking drop action |
| `BASE,angle` / `SHOULDER,angle` / `ELBOW,angle` / `GRIPPER,angle` | Direct calibrated joint target |

The Arduino periodically returns:

`TEL,distance_cm,fault,holding,base,shoulder,elbow,gripper`

The `holding` field currently means that the pick action reached its close-and-lift phase. It is **not proof of physical grasp** until a grip sensor is added and wired into the firmware.

## Install and run

### Arduino

Install the legacy Adafruit Motor Shield V1 library. The official guide says to select the V1 `AFMotor` library [1]. Open `arduino/bottle_robot.ino` in the Arduino IDE, select the correct board and serial port, verify the pin map, and upload it with the wheels lifted off the floor.

Before connecting the arm, test `HOME`, each direct servo command, `DRIVE,60,60`, and `STOP`. Keep one hand on the physical emergency-stop. If any motor direction is reversed, swap that motor’s two wires or invert the corresponding software command after labeling the wiring.

### Raspberry Pi

Create a virtual environment, install the base dependencies, and run the red fallback detector for bench calibration:

```bash
cd /home/ubuntu/bottle_robot
python3 -m venv .venv
. .venv/bin/activate
pip install -r pi/requirements.txt
python3 pi/autonomy.py --port /dev/serial/by-id/YOUR_ARDUINO_DEVICE --detector red
```

If Picamera2 is not installed or the camera is a USB webcam, the program falls back to OpenCV/V4L2. Raspberry Pi’s current camera stack is based on libcamera/rpicam, and Picamera2 is the Python path for supported Pi cameras [2].

The program writes `robot_run.csv` with state, ultrasonic distance, holding flag, and detection values. Use `--headless` only after the robot has passed interactive bench tests.

## Training the bottle detector

The red fallback is only for controlled calibration. For general bottle appearance, train a single-class detector using images from the real camera and environment. Capture transparent, clear, colored, crushed, partially occluded, upright, and lying bottles. Include empty scenes and unrelated red/blue objects as negatives. Label the visible bottle bounding box in YOLO format.

Use this directory structure:

```text
training/dataset/
├── images/train/
├── images/val/
├── labels/train/
├── labels/val/
└── data.yaml
```

The provided `training/data.yaml` defines one class, `bottle`. After collecting and labeling the images:

```bash
cd /home/ubuntu/bottle_robot
. .venv/bin/activate
python3 training/train_bottle.py \
  --data training/data.yaml \
  --model yolo11n.pt \
  --epochs 80 \
  --imgsz 416 \
  --device cpu
```

Copy the best weights to the Pi and run:

```bash
python3 pi/autonomy.py \
  --port /dev/serial/by-id/YOUR_ARDUINO_DEVICE \
  --detector yolo \
  --model /home/pi/models/bottle_robot/weights/best.pt
```

Ultralytics documents local Raspberry Pi inference and recommends embedded-oriented export options such as NCNN for ARM deployment [3]. For a Pi with limited CPU performance, export and benchmark a small model on the actual board rather than assuming that desktop inference speed will carry over.

## Calibration procedure

### 1. Power and emergency-stop test

With all wheels and the arm unloaded, confirm battery polarity, fuse rating, separate motor and servo rails, common ground, and emergency-stop operation. Activate the stop while a motor is turning. The motor must lose power even if the Pi is disconnected.

### 2. Servo limit calibration

Remove the gripper fingers or keep them clear of the workspace. Move one joint at a time using direct commands. Determine conservative minimum and maximum angles that do not bind, stall, collide with the chassis, or pull against a hard stop. Replace the starting constants in the Arduino file. Never calibrate by driving into a hard mechanical stop.

### 3. Gripper calibration

Place bottles of known diameter at the actual pickup distance. Record the camera bounding-box width in pixels and the servo angle that closes around each bottle without crushing it. Replace `GRIPPER_CALIBRATION` in `pi/autonomy.py`. If bottle distance changes materially, use depth or a calibrated geometric model; image width alone is not universal.

### 4. Drive calibration

Raise the chassis, command each wheel group at low speed, and verify direction. On the floor, measure the distance traveled in 1 second at several PWM values. Measure the time required for a 90-degree pivot. Replace the timed route constants only after repeating the measurements in both directions with the intended payload.

### 5. Ultrasonic calibration

Place a flat target at known distances and compare telemetry. Set `ULTRA_STOP_CM` above the measured stopping distance plus a margin. An ultrasonic sensor can miss thin, angled, soft, or acoustically difficult objects, so it is not a substitute for a physical bumper or a complete perimeter safety system.

### 6. Pick calibration

Use a lightweight empty plastic bottle first. Place the robot manually so the bottle is centered and the chassis is stationary. Test `PICK` with the wheels lifted, then on the floor with the emergency-stop ready. Add a grip sensor and modify the `holding` telemetry before permitting autonomous carry.

### 7. Drop calibration

Use an empty bin with a wide opening. Run the timed drop route at low speed. If the robot does not return to the bin within repeatable tolerance, stop using the timed route and add encoders or a visual drop marker.

## Bench and field test gates

| Gate | Pass condition | Do not proceed if |
|---|---|---|
| E-stop | Actuator power is removed instantly | Motors coast unpredictably or power remains present |
| Watchdog | Unplugged Pi causes Arduino drive stop within the configured timeout | Robot keeps moving |
| Ultrasonic | Drive stops before the configured obstacle threshold | Sensor is noisy, blind, or stop is too late |
| Serial | Every command receives expected acknowledgement/telemetry | Commands are silently lost or duplicated |
| Arm | Every joint reaches calibrated targets without binding | A servo buzzes, overheats, or hits a hard stop |
| Gripper | Three bottle sizes can be held without crushing/slipping | Pickup is inferred only from software state |
| Vision | Bottle is detected across the intended lighting range | Detection triggers on people, furniture, or colored clutter |
| Navigation | The robot reaches the bin repeatedly from the test start pose | Timed route drifts or collides |
| Recovery | Lost target and failed pickup end in a stopped bounded state | Robot retries forever or wanders without limit |

## Known limitations and next upgrades

The current implementation is a robust bring-up baseline, not a finished industrial robot. Add wheel encoders and an IMU for dead-reckoning, a bumper or 2D lidar for obstacle coverage, a gripper microswitch or force sensor for grasp verification, a battery-voltage monitor, and a visual marker for the drop station. A full autonomous navigation stack also needs a map/localization strategy; ultrasonic range alone cannot provide reliable localization.

The biggest mechanical risk is the gripper. A servo angle mapped from camera width is an open-loop approximation. A compliant gripper limits damage, but **true adaptive gripping requires feedback**: jaw position, force, motor current, or a contact switch. Do not describe a bottle as picked until that feedback is present.

## References

[1]: https://learn.adafruit.com/adafruit-motor-shield?view=all "Adafruit Motor Shield V1 documentation"
[2]: https://www.raspberrypi.com/documentation/computers/camera_software.html "Raspberry Pi camera software documentation"
[3]: https://docs.ultralytics.com/guides/raspberry-pi "Ultralytics Raspberry Pi deployment guide"
