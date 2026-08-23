Autonomous Bottle-Picking Robot

Overview

This repository contains work-in-progress code, docs and scripts for an autonomous bottle-picking robot. The design uses ROS2 for modular nodes (perception, sensors, gripper control, autonomy) with a hybrid AI stack: on-device perception models for real-time processing and a cloud LLM (Gemini / NVIDIA) for high-level planning and dynamic code/command generation.

High-level architecture

- ros2_ws/ - ROS2 workspace (packages live under src/)
  - ros2_bottle_robot/ - initial Python package (nodes for perception, agent, gripper, sensors)
- capture_images.py, train_bottle.py - scripts to capture and train the perception model
- autonomy.py, test_logic.py - existing automation logic; plan to migrate to ROS2 nodes
- bottle_robot.ino - microcontroller code for low-level motor/servo control

Cloud LLM integration

- The system supports a hybrid mode: on-device perception + cloud LLM for planning.
- Supply API key securely using environment variables (preferred) or a local file readable only by the robot user.
  - LLM_PROVIDER: "gemini" or "nvidia"
  - LLM_API_KEY: your API key
- Example (bash):
  export LLM_PROVIDER=gemini
  export LLM_API_KEY="<your-key>"

Getting started (development)

1. Install ROS2 for your platform (choose a distro compatible with your device). Follow official ROS2 install docs.
2. Set up workspace:
   cd /home/user/bottle_robot_project
   source /opt/ros/<distro>/setup.bash
   colcon build --symlink-install --workspace ros2_ws
3. Run nodes (examples)
   source ros2_ws/install/setup.bash
   ros2 run ros2_bottle_robot perception_node

Security and safety

- The LLM agent is powerful. By default the repo will provide a conservative configuration: dry-run or human-approval modes before allowing the agent to push code changes or execute commands that affect hardware.
- Use emergency stop (E-Stop) physical button and software safety checks (max speed, distance thresholds).

Next steps (already added as todos in the session DB):
- Setup ROS2 workspace and initial package
- Implement perception node and model conversion for Coral/USB accelerator
- Integrate ultrasonic sensor driver
- Implement adaptive gripper controller with calibration routine
- Add LLM-based agent with sandboxed code-writing and human-approval options

Web dashboard

A local network dashboard is included for system monitoring and command testing:

1. Install project dependencies: `python3 -m pip install -r requirements.txt`
2. Launch the dashboard: `python3 web_dashboard.py`
3. Open the Pi's local IP on port 5000, for example `http://192.168.0.10:5000`

The dashboard provides live status cards, command buttons, a telemetry chart, and a log stream. It is intended for local-lab use only and does not replace the Arduino safety layer or physical emergency stop.

If you want, next actions can be:
- Implement the perception node prototype (fast): start with a ROS2 Python node that streams camera frames and logs detections
- Add the ultrasonic ROS2 node and test with hardware
- Implement basic gripper controller with simulated inputs
 
Tell me which task to prioritize and whether to scaffold more ROS2 nodes now or implement a full perception pipeline first.