#include <Arduino.h>
#include <Wire.h>
#include <LiquidCrystal_I2C.h>

// ESP32 DevKit V1 pin map. This matches the browser Wokwi I2C LCD setup.
namespace Pins {
constexpr uint8_t trig = 5;
constexpr uint8_t echo = 18;
constexpr uint8_t buzzer = 25;
constexpr uint8_t lcdSda = 21;
constexpr uint8_t lcdScl = 22;
}

constexpr uint32_t SERIAL_BAUD = 9600;
constexpr uint32_t SAMPLE_INTERVAL_MS = 300;
constexpr uint32_t ECHO_TIMEOUT_US = 30000;
constexpr int STOP_DISTANCE_CM = 50;
constexpr int CAUTION_DISTANCE_CM = 100;
constexpr int MAX_VALID_CM = 400;
constexpr int INVALID_READING = -1;

constexpr uint8_t LCD_I2C_ADDRESS = 0x27;
LiquidCrystal_I2C lcd(LCD_I2C_ADDRESS, 16, 2);

uint32_t lastSampleAt = 0;

int readDistanceCm() {
  digitalWrite(Pins::trig, LOW);
  delayMicroseconds(3);
  digitalWrite(Pins::trig, HIGH);
  delayMicroseconds(10);
  digitalWrite(Pins::trig, LOW);

  const uint32_t duration = pulseIn(Pins::echo, HIGH, ECHO_TIMEOUT_US);
  if (duration == 0) return INVALID_READING;

  const int distance = static_cast<int>(duration * 0.0343f / 2.0f);
  if (distance <= 0 || distance > MAX_VALID_CM) return INVALID_READING;
  return distance;
}

void updateDisplay(int distanceCm) {
  lcd.setCursor(0, 0);
  lcd.print("Distance:       ");
  lcd.setCursor(10, 0);
  if (distanceCm == INVALID_READING) {
    lcd.print("--");
  } else {
    lcd.print(distanceCm);
    lcd.print("cm ");
  }

  lcd.setCursor(0, 1);
  if (distanceCm == INVALID_READING) {
    lcd.print("Sensor error!    ");
    tone(Pins::buzzer, 500, 100);
  } else if (distanceCm < STOP_DISTANCE_CM) {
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
  Wire.begin(Pins::lcdSda, Pins::lcdScl);
  lcd.init();
  lcd.backlight();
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

  // Serial protocol for the existing RFC2217 host bridge.
  // ERR is deliberately not a valid distance and is never forwarded as clear.
  if (distanceCm == INVALID_READING) {
    Serial.println("ERR");
  } else {
    Serial.println(distanceCm);
  }
}