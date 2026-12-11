#include <Arduino.h>
#include <LiquidCrystal.h>

// ESP32 DevKitC V4 pin map used by diagram.json.
namespace Pins {
constexpr uint8_t trig = 5;
constexpr uint8_t echo = 18;
constexpr uint8_t buzzer = 25;
constexpr uint8_t lcdRs = 22;
constexpr uint8_t lcdEnable = 23;
constexpr uint8_t lcdD4 = 19;
constexpr uint8_t lcdD5 = 21;
constexpr uint8_t lcdD6 = 16;
constexpr uint8_t lcdD7 = 17;
}

constexpr uint32_t SERIAL_BAUD = 9600;
constexpr uint32_t SAMPLE_INTERVAL_MS = 300;
constexpr uint32_t ECHO_TIMEOUT_US = 30000;
constexpr int STOP_DISTANCE_CM = 50;
constexpr int CAUTION_DISTANCE_CM = 100;
constexpr int INVALID_DISTANCE_CM = 400;

LiquidCrystal lcd(Pins::lcdRs, Pins::lcdEnable, Pins::lcdD4,
                  Pins::lcdD5, Pins::lcdD6, Pins::lcdD7);

uint32_t lastSampleAt = 0;

int readDistanceCm() {
  digitalWrite(Pins::trig, LOW);
  delayMicroseconds(3);
  digitalWrite(Pins::trig, HIGH);
  delayMicroseconds(10);
  digitalWrite(Pins::trig, LOW);

  const uint32_t duration = pulseIn(Pins::echo, HIGH, ECHO_TIMEOUT_US);
  if (duration == 0) {
    return INVALID_DISTANCE_CM;
  }

  const int distance = static_cast<int>(duration * 0.0343f / 2.0f);
  if (distance <= 0 || distance > INVALID_DISTANCE_CM) {
    return INVALID_DISTANCE_CM;
  }
  return distance;
}

void updateDisplay(int distanceCm) {
  lcd.setCursor(0, 0);
  lcd.print("Distance:       ");
  lcd.setCursor(10, 0);
  if (distanceCm >= INVALID_DISTANCE_CM) {
    lcd.print("--");
  } else {
    lcd.print(distanceCm);
    lcd.print("cm ");
  }

  lcd.setCursor(0, 1);
  if (distanceCm < STOP_DISTANCE_CM) {
    lcd.print("STOP! Obstacle   ");
    tone(Pins::buzzer, 2000);
  } else if (distanceCm < CAUTION_DISTANCE_CM) {
    lcd.print("Caution ahead    ");
    tone(Pins::buzzer, 1000, 100);
  } else {
    lcd.print("Path is clear    ");
    noTone(Pins::buzzer);
  }
}

void setup() {
  pinMode(Pins::trig, OUTPUT);
  pinMode(Pins::echo, INPUT);
  pinMode(Pins::buzzer, OUTPUT);
  digitalWrite(Pins::trig, LOW);

  Serial.begin(SERIAL_BAUD);
  lcd.begin(16, 2);
  lcd.clear();
  lcd.setCursor(0, 0);
  lcd.print("Indoor Nav ESP32");
  lcd.setCursor(0, 1);
  lcd.print("Sensor starting");
  delay(800);
}

void loop() {
  const uint32_t now = millis();
  if (now - lastSampleAt < SAMPLE_INTERVAL_MS) {
    delay(5);
    return;
  }
  lastSampleAt = now;

  const int distanceCm = readDistanceCm();
  updateDisplay(distanceCm);

  // Keep the legacy bridge protocol: one numeric distance per line.
  // Do not print debug text to Serial while the bridge is connected.
  Serial.println(distanceCm);
}
