#include <Servo.h>
#include <AFMotor.h>
#include <string.h>
#include <stdlib.h>

/*
  Bottle Robot low-level controller
  Target: Arduino Uno/Nano + Adafruit Motor Shield V1 (AFMotor library)

  IMPORTANT: This pin map assumes the V1 shield. The V1 shield uses D3,D4,D5,D6,
  D7,D8,D11,D12 for its motor/latch interface and D9/D10 for servo headers.
  Ultrasonic is moved to A0/A1 to avoid the user's original D11/D7 conflict.

  Line protocol, terminated by '\n':
    PING\n
    DRIVE,<left -255..255>,<right -255..255>\n
    STOP\n    HOME\n    PICK,<gripper angle 0..180>\n    DROP\n    BASE,<angle>\n    SHOULDER,<angle>\n    ELBOW,<angle>\n    GRIPPER,<angle>\n    RESET_FAULT\n
  Replies:
    ACK,<command>\n
    DONE,PICK\n    DONE,DROP\n    DONE,HOME\n    NAK,<reason>\n
  Telemetry every 100 ms:
    TEL,<distance_cm>,<fault>,<holding>,<base>,<shoulder>,<elbow>,<gripper>\n
  The arm angles below are safe starting values only. Calibrate them on the
  actual mechanism with the wheels lifted and a physical emergency stop.
*/

// ----- Servos: update these limits for the real mechanism -----
const byte SHOULDER_PIN = 2;
const byte ELBOW_PIN    = 13;
const byte GRIPPER_PIN  = 10;
const byte BASE_PIN     = 9;
const byte BATTERY_PIN  = A2;

const int SHOULDER_HOME = 120;
const int ELBOW_HOME     = 80;
const int GRIPPER_OPEN   = 100;
const int GRIPPER_SAFE   = 50;
const int BASE_HOME      = 90;

const int SHOULDER_MIN = 10,  SHOULDER_MAX = 170;
const int ELBOW_MIN    = 10,  ELBOW_MAX    = 170;
const int GRIPPER_MIN  = 20,  GRIPPER_MAX = 160;
const int BASE_MIN     = 10,  BASE_MAX    = 170;

// A0/A1 are intentionally used because the V1 shield consumes several digital pins.
const byte TRIG_PIN = A0;
const byte ECHO_PIN = A1;
const float ULTRA_STOP_CM = 24.0f;
const unsigned long ULTRA_PERIOD_MS = 70;

const unsigned long SERIAL_WATCHDOG_MS = 1200;
const unsigned long TELEMETRY_PERIOD_MS = 100;
const unsigned long SERVO_STEP_PERIOD_MS = 15;

AF_DCMotor m1(1, MOTOR12_1KHZ);
AF_DCMotor m2(2, MOTOR12_1KHZ);
AF_DCMotor m3(3, MOTOR34_1KHZ);
AF_DCMotor m4(4, MOTOR34_1KHZ);

Servo shoulder, elbow, gripper, baseServo;

char rx[80];
byte rxLen = 0;
unsigned long lastPiContact = 0;
unsigned long lastTelemetry = 0;
unsigned long lastUltrasonic = 0;
unsigned long lastServoStep = 0;

int targetShoulder = SHOULDER_HOME;
int targetElbow = ELBOW_HOME;
int targetGripper = GRIPPER_OPEN;
int targetBase = BASE_HOME;

int leftCommand = 0;
int rightCommand = 0;
float distanceCm = 999.0f;
bool holding = false;
bool emergencyLatched = false;
bool obstacleStop = false;
float batteryVoltage = 0.0f;

// ----- Non-blocking arm action state -----
enum Action { ACTION_NONE, ACTION_HOME, ACTION_PICK, ACTION_DROP };
Action action = ACTION_NONE;
byte actionStep = 0;
unsigned long actionDeadline = 0;
int requestedGrip = GRIPPER_SAFE;

void setup() {
  Serial.begin(115200);
  pinMode(TRIG_PIN, OUTPUT);
  pinMode(ECHO_PIN, INPUT);

  shoulder.attach(SHOULDER_PIN);
  elbow.attach(ELBOW_PIN);
  gripper.attach(GRIPPER_PIN);
  baseServo.attach(BASE_PIN);

  shoulder.write(SHOULDER_HOME);
  elbow.write(ELBOW_HOME);
  gripper.write(GRIPPER_OPEN);
  baseServo.write(BASE_HOME);

  stopDrive();
  lastPiContact = millis();
  Serial.println(F("READY,1"));
}

void loop() {
  unsigned long now = millis();
  readSerialNonBlocking();

  if (now - lastUltrasonic >= ULTRA_PERIOD_MS) {
    lastUltrasonic = now;
    distanceCm = measureDistanceCm();
    if (distanceCm > 0 && distanceCm < ULTRA_STOP_CM && (leftCommand != 0 || rightCommand != 0)) {
      obstacleStop = true;
      stopDrive();
    } else if (distanceCm >= ULTRA_STOP_CM || distanceCm == 999.0f) {
      obstacleStop = false;
    }
  }

  if (now - lastPiContact > SERIAL_WATCHDOG_MS) {
    stopDrive();
    if (action == ACTION_NONE) {
      emergencyLatched = true;
    }
  }

  updateServos(now);
  updateAction(now);

  if (now - lastTelemetry >= TELEMETRY_PERIOD_MS) {
    lastTelemetry = now;
    sendTelemetry();
  }
}

void readSerialNonBlocking() {
  while (Serial.available() > 0) {
    char c = (char)Serial.read();
    if (c == '\r') continue;
    if (c == '\n') {
      rx[rxLen] = '\0';
      if (rxLen > 0) handleLine(rx);
      rxLen = 0;
    } else if (rxLen < sizeof(rx) - 1) {
      rx[rxLen++] = c;
    } else {
      rxLen = 0;
      Serial.println(F("NAK,LINE_TOO_LONG"));
    }
  }
}

void handleLine(char *line) {
  char *cmd = strtok(line, ",");
  if (!cmd) return;
  lastPiContact = millis();

  if (!strcmp(cmd, "PING")) {
    Serial.println(F("PONG"));
    return;
  }
  if (!strcmp(cmd, "STOP")) {
    stopDrive();
    action = ACTION_NONE;
    emergencyLatched = false;
    Serial.println(F("ACK,STOP"));
    return;
  }
  if (!strcmp(cmd, "ENABLE_MANUAL")) {
    emergencyLatched = false;
    obstacleStop = false;
    Serial.println(F("ACK,ENABLE_MANUAL"));
    return;
  }
  if (!strcmp(cmd, "DISABLE_MOTION")) {
    stopDrive();
    action = ACTION_NONE;
    emergencyLatched = true;
    Serial.println(F("ACK,DISABLE_MOTION"));
    return;
  }
  if (!strcmp(cmd, "RESET_FAULT")) {
    emergencyLatched = false;
    obstacleStop = false;
    Serial.println(F("ACK,RESET_FAULT"));
    return;
  }
  if (!strcmp(cmd, "DRIVE")) {
    char *a = strtok(NULL, ",");
    char *b = strtok(NULL, ",");
    if (!a || !b) { Serial.println(F("NAK,DRIVE_ARGS")); return; }
    int left = constrain(atoi(a), -255, 255);
    int right = constrain(atoi(b), -255, 255);
    if (emergencyLatched) { Serial.println(F("NAK,FAULT")); return; }
    if (obstacleStop && (left != 0 || right != 0)) { Serial.println(F("NAK,OBSTACLE")); return; }
    if (action != ACTION_NONE) { Serial.println(F("NAK,ACTION_BUSY")); return; }
    setDrive(left, right);
    Serial.println(F("ACK,DRIVE"));
    return;
  }
  if (!strcmp(cmd, "BASE")) {
    char *a = strtok(NULL, ",");
    if (!a) { Serial.println(F("NAK,BASE_ARGS")); return; }
    targetBase = constrain(atoi(a), BASE_MIN, BASE_MAX);
    Serial.println(F("ACK,BASE"));
    return;
  }
  if (!strcmp(cmd, "SHOULDER")) {
    char *a = strtok(NULL, ",");
    if (!a) { Serial.println(F("NAK,SHOULDER_ARGS")); return; }
    targetShoulder = constrain(atoi(a), SHOULDER_MIN, SHOULDER_MAX);
    Serial.println(F("ACK,SHOULDER"));
    return;
  }
  if (!strcmp(cmd, "ELBOW")) {
    char *a = strtok(NULL, ",");
    if (!a) { Serial.println(F("NAK,ELBOW_ARGS")); return; }
    targetElbow = constrain(atoi(a), ELBOW_MIN, ELBOW_MAX);
    Serial.println(F("ACK,ELBOW"));
    return;
  }
  if (!strcmp(cmd, "GRIPPER")) {
    char *a = strtok(NULL, ",");
    if (!a) { Serial.println(F("NAK,GRIPPER_ARGS")); return; }
    targetGripper = constrain(atoi(a), GRIPPER_MIN, GRIPPER_MAX);
    Serial.println(F("ACK,GRIPPER"));
    return;
  }
  if (!strcmp(cmd, "HOME")) {
    if (action != ACTION_NONE) { Serial.println(F("NAK,ACTION_BUSY")); return; }
    beginAction(ACTION_HOME, 0);
    Serial.println(F("ACK,HOME"));
    return;
  }
  if (!strcmp(cmd, "PICK")) {
    char *a = strtok(NULL, ",");
    if (!a) { Serial.println(F("NAK,PICK_ARGS")); return; }
    int grip = constrain(atoi(a), GRIPPER_MIN, GRIPPER_MAX);
    if (holding) { Serial.println(F("NAK,HOLDING")); return; }
    if (action != ACTION_NONE) { Serial.println(F("NAK,ACTION_BUSY")); return; }
    beginAction(ACTION_PICK, grip);
    Serial.println(F("ACK,PICK"));
    return;
  }
  if (!strcmp(cmd, "DROP")) {
    if (!holding) { Serial.println(F("NAK,EMPTY")); return; }
    if (action != ACTION_NONE) { Serial.println(F("NAK,ACTION_BUSY")); return; }
    beginAction(ACTION_DROP, 0);
    Serial.println(F("ACK,DROP"));
    return;
  }
  Serial.println(F("NAK,UNKNOWN_COMMAND"));
}

void setDrive(int left, int right) {
  leftCommand = left;
  rightCommand = right;
  setOneMotor(m1, left);
  setOneMotor(m2, left);
  setOneMotor(m3, right);
  setOneMotor(m4, right);
}

void setOneMotor(AF_DCMotor &motor, int command) {
  int speed = abs(command);
  speed = constrain(speed, 0, 255);
  motor.setSpeed(speed);
  if (command > 0) motor.run(FORWARD);
  else if (command < 0) motor.run(BACKWARD);
  else motor.run(RELEASE);
}

void stopDrive() {
  leftCommand = 0;
  rightCommand = 0;
  m1.run(RELEASE); m2.run(RELEASE); m3.run(RELEASE); m4.run(RELEASE);
  m1.setSpeed(0); m2.setSpeed(0); m3.setSpeed(0); m4.setSpeed(0);
}

float measureDistanceCm() {
  digitalWrite(TRIG_PIN, LOW);
  delayMicroseconds(2);
  digitalWrite(TRIG_PIN, HIGH);
  delayMicroseconds(10);
  digitalWrite(TRIG_PIN, LOW);
  unsigned long duration = pulseIn(ECHO_PIN, HIGH, 12000UL);
  if (duration == 0) return 999.0f;
  return (float)duration * 0.0343f / 2.0f;
}

void updateServos(unsigned long now) {
  if (now - lastServoStep < SERVO_STEP_PERIOD_MS) return;
  lastServoStep = now;
  stepServo(shoulder, targetShoulder);
  stepServo(elbow, targetElbow);
  stepServo(gripper, targetGripper);
  stepServo(baseServo, targetBase);
}

void stepServo(Servo &s, int target) {
  int current = s.read();
  if (current < target) s.write(current + 1);
  else if (current > target) s.write(current - 1);
}

bool servoAtTargets() {
  return shoulder.read() == targetShoulder && elbow.read() == targetElbow &&
         gripper.read() == targetGripper && baseServo.read() == targetBase;
}

void beginAction(Action next, int grip) {
  stopDrive();
  action = next;
  actionStep = 0;
  requestedGrip = grip;
  actionDeadline = millis();
}

void updateAction(unsigned long now) {
  if (action == ACTION_NONE) return;
  if (now < actionDeadline) return;

  if (action == ACTION_HOME) {
    if (actionStep == 0) {
      targetBase = BASE_HOME; targetShoulder = SHOULDER_HOME;
      targetElbow = ELBOW_HOME; targetGripper = GRIPPER_OPEN;
      actionStep = 1; actionDeadline = now + 100;
    } else if (servoAtTargets()) {
      holding = false; action = ACTION_NONE; Serial.println(F("DONE,HOME"));
    } else {
      actionDeadline = now + 40;
    }
    return;
  }

  if (action == ACTION_PICK) {
    switch (actionStep) {
      case 0:
        targetGripper = GRIPPER_OPEN; actionStep = 1; actionDeadline = now + 250; break;
      case 1:
        targetShoulder = 90; actionStep = 2; actionDeadline = now + 250; break;
      case 2:
        targetElbow = 150; actionStep = 3; actionDeadline = now + 500; break;
      case 3:
        targetGripper = requestedGrip; actionStep = 4; actionDeadline = now + 550; break;
      case 4:
        // Without a physical grip sensor this is only a command completion.
        // The Pi must treat this as "grip commanded" rather than guaranteed possession.
        holding = true; targetElbow = ELBOW_HOME; actionStep = 5; actionDeadline = now + 450; break;
      case 5:
        targetShoulder = SHOULDER_HOME; actionStep = 6; actionDeadline = now + 500; break;
      case 6:
        action = ACTION_NONE; Serial.println(F("DONE,PICK")); break;
    }
    return;
  }

  if (action == ACTION_DROP) {
    switch (actionStep) {
      case 0:
        targetShoulder = 95; actionStep = 1; actionDeadline = now + 400; break;
      case 1:
        targetElbow = 145; actionStep = 2; actionDeadline = now + 450; break;
      case 2:
        targetGripper = GRIPPER_OPEN; actionStep = 3; actionDeadline = now + 450; break;
      case 3:
        holding = false; targetElbow = ELBOW_HOME; targetShoulder = SHOULDER_HOME;
        actionStep = 4; actionDeadline = now + 500; break;
      case 4:
        action = ACTION_NONE; Serial.println(F("DONE,DROP")); break;
    }
  }
}

const char *actionName() {
  switch (action) {
    case ACTION_HOME: return "HOME";
    case ACTION_PICK: return "PICK";
    case ACTION_DROP: return "DROP";
    default: return "IDLE";
  }
}

void sendTelemetry() {
  batteryVoltage = analogRead(BATTERY_PIN) * (5.0f / 1023.0f) * 2.0f;
  Serial.print(F("TEL,"));
  Serial.print(distanceCm, 1); Serial.print(',');
  Serial.print(emergencyLatched ? 1 : 0); Serial.print(',');
  Serial.print(holding ? 1 : 0); Serial.print(',');
  Serial.print(baseServo.read()); Serial.print(',');
  Serial.print(shoulder.read()); Serial.print(',');
  Serial.print(elbow.read()); Serial.print(',');
  Serial.print(gripper.read()); Serial.print(',');
  Serial.print(batteryVoltage, 2); Serial.print(',');
  Serial.println(actionName());
}
