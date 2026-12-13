// Indoor Navigation cane - ESP32 DevKit V1 firmware (Wokwi simulation / real hardware path).
//
// Python (Flask) is the navigation brain. The ESP32 only does hardware: it reads the HC-SR04, shows text on the
// I2C LCD and drives the buzzer. Obstacle warnings are decided LOCALLY and always win over navigation text.
//
// Two transports (choose at build time with -DNAV_USE_WIFI=0|1, default 0):
//   0  Serial (default). One line per sample: a whole number of cm, or the word ERR. Used by wokwi/bridge.py with
//      Wokwi for VS Code (RFC2217) and by plain serial monitors. The LCD shows the local distance warning only.
//   1  WiFi HTTP. The ESP32 sends each valid reading to GET <server>/obstacle/<cm> and reads the current
//      navigation instruction from GET <server>/device/text (4 plain-text lines: LCD line 1, LCD line 2, beep
//      code, message id). Needs a backend the simulator/board can reach (see wokwi/README.md).
//
// Safety rules (both transports):
//   * A failed or out-of-range measurement is INVALID. It is never sent as a number and never shown as clear.
//   * Distance < 50 cm shows STOP and sounds the alarm, whatever the backend says.
//   * In WiFi mode, if no valid instruction arrived for NAV_LINK_TIMEOUT_MS the LCD shows NO NAV LINK and no
//     turn beeps are played (an old instruction is never shown as current).
//
// Secrets: NAV_DEVICE_TOKEN must NOT be committed. Pass it at build time, for example
//   PowerShell: $env:NAV_DEVICE_TOKEN="..." ; pio run -e esp32dev_wifi
// (see platformio.ini). In the Wokwi browser editor, type it into your PRIVATE project only.

#include <Arduino.h>
#include <Wire.h>
#include <LiquidCrystal_I2C.h>

#ifndef NAV_USE_WIFI
#define NAV_USE_WIFI 0
#endif

#if NAV_USE_WIFI
#include <WiFi.h>
#include <WiFiClientSecure.h>
#include <HTTPClient.h>
#ifndef NAV_WIFI_SSID
#define NAV_WIFI_SSID "Wokwi-GUEST"        // Wokwi's simulated access point
#endif
#ifndef NAV_WIFI_PASSWORD
#define NAV_WIFI_PASSWORD ""
#endif
#ifndef NAV_SERVER_URL
// With the Wokwi Private IoT Gateway (paid) the host PC is reachable as host.wokwi.internal.
// For a public backend use an https:// URL AND define NAV_ROOT_CA (see README).
#define NAV_SERVER_URL "http://host.wokwi.internal:5000"
#endif
#ifndef NAV_DEVICE_TOKEN
#define NAV_DEVICE_TOKEN ""                // empty = the backend must not require a token
#endif
#endif  // NAV_USE_WIFI

// ESP32 DevKit V1 pin map. This matches the browser Wokwi I2C LCD setup.
namespace Pins {
constexpr uint8_t trig = 5;
constexpr uint8_t echo = 18;
constexpr uint8_t buzzer = 25;
constexpr uint8_t lcdSda = 21;
constexpr uint8_t lcdScl = 22;
}  // namespace Pins

constexpr uint32_t SERIAL_BAUD = 9600;
constexpr uint32_t SAMPLE_INTERVAL_MS = 300;
constexpr uint32_t ECHO_TIMEOUT_US = 30000;
constexpr int STOP_DISTANCE_CM = 50;
constexpr int CAUTION_DISTANCE_CM = 100;
constexpr int MAX_VALID_CM = 400;     // HC-SR04 useful range
constexpr int INVALID_READING = -1;   // timeout / out of range: NEVER treated as clear
constexpr uint32_t NAV_LINK_TIMEOUT_MS = 5000;
constexpr uint32_t NET_INTERVAL_MS = 500;
constexpr uint16_t HTTP_TIMEOUT_MS = 1500;

constexpr uint8_t LCD_I2C_ADDRESS = 0x27;
LiquidCrystal_I2C lcd(LCD_I2C_ADDRESS, 16, 2);

uint32_t lastSampleAt = 0;

// ------------------------------------------------------------------ ultrasonic sensor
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

// ------------------------------------------------------------------ LCD helper (redraw only on change)
char shownLine[2][17] = {"", ""};

void showLines(const char* l1, const char* l2) {
  const char* lines[2] = {l1, l2};
  for (uint8_t row = 0; row < 2; row++) {
    char buf[17];
    size_t n = 0;
    for (; n < 16 && lines[row][n] != '\0'; n++) {
      const char c = lines[row][n];
      buf[n] = (c >= 32 && c < 127) ? c : '?';      // LCD shows plain ASCII only
    }
    for (; n < 16; n++) buf[n] = ' ';
    buf[16] = '\0';
    if (strcmp(buf, shownLine[row]) != 0) {
      strcpy(shownLine[row], buf);
      lcd.setCursor(0, row);
      lcd.print(buf);
    }
  }
}

// ------------------------------------------------------------------ non-blocking buzzer patterns
struct Beep {
  uint16_t freq;   // 0 = silence
  uint16_t ms;
};
const Beep PAT_LEFT[] = {{880, 150}, {0, 0}};
const Beep PAT_RIGHT[] = {{880, 120}, {0, 100}, {880, 120}, {0, 0}};
const Beep PAT_ARRIVE[] = {{660, 150}, {0, 60}, {880, 150}, {0, 60}, {1320, 250}, {0, 0}};
const Beep PAT_WARN[] = {{1000, 200}, {0, 0}};
const Beep PAT_EMERGENCY[] = {{2000, 250}, {0, 120}, {2000, 250}, {0, 0}};

const Beep* activePattern = nullptr;
uint8_t patternIndex = 0;
uint32_t patternStepAt = 0;

void startPattern(const Beep* p) {
  activePattern = p;
  patternIndex = 0;
  patternStepAt = 0;
}

void stopPattern() {
  activePattern = nullptr;
  noTone(Pins::buzzer);
}

void servicePattern(uint32_t now) {
  if (activePattern == nullptr) return;
  if (patternStepAt != 0 && now - patternStepAt < activePattern[patternIndex].ms) return;
  if (patternStepAt != 0) patternIndex++;
  const Beep& step = activePattern[patternIndex];
  if (step.ms == 0) {                              // end marker
    stopPattern();
    return;
  }
  patternStepAt = now;
  if (step.freq == 0) noTone(Pins::buzzer);
  else tone(Pins::buzzer, step.freq);
}

// ------------------------------------------------------------------ navigation instruction (WiFi mode)
struct Instruction {
  char line1[17];
  char line2[17];
  char beep[12];
  long messageId;
  uint32_t receivedAt;   // millis() of the last valid instruction; 0 = never
};

#if NAV_USE_WIFI
volatile int sharedDistance = INVALID_READING;      // written by loop(), read by netTask()
Instruction instruction = {"", "", "none", -1, 0};
portMUX_TYPE instructionLock = portMUX_INITIALIZER_UNLOCKED;

const char* secureCaOrNull() {
#ifdef NAV_ROOT_CA
  return NAV_ROOT_CA;
#else
  return nullptr;
#endif
}

// One HTTP GET. Returns the HTTP status (or a negative HTTPClient error). Body is copied into `body`.
int httpGet(const String& url, String& body) {
  HTTPClient http;
  http.setTimeout(HTTP_TIMEOUT_MS);
  http.setConnectTimeout(HTTP_TIMEOUT_MS);
  WiFiClient plain;
  WiFiClientSecure secure;
  bool started;
  if (url.startsWith("https://")) {
    // Never silently skip certificate checks: HTTPS needs a root CA compiled in.
    const char* ca = secureCaOrNull();
    if (ca == nullptr) return -100;
    secure.setCACert(ca);
    started = http.begin(secure, url);
  } else {
    started = http.begin(plain, url);
  }
  if (!started) return -101;
  if (strlen(NAV_DEVICE_TOKEN) > 0) http.addHeader("X-Device-Token", NAV_DEVICE_TOKEN);
  const int code = http.GET();
  if (code > 0) body = http.getString();
  http.end();
  return code;
}

// Parse the 4-line plain-text answer of GET /device/text into `out`. Returns false if it is malformed.
bool parseInstruction(const String& text, Instruction& out) {
  String parts[4];
  int start = 0;
  for (int i = 0; i < 4; i++) {
    const int nl = text.indexOf('\n', start);
    if (nl < 0 && i < 3) return false;
    parts[i] = (nl < 0) ? text.substring(start) : text.substring(start, nl);
    start = nl + 1;
  }
  parts[3].trim();
  if (parts[3].length() == 0) return false;
  for (size_t i = 0; i < parts[3].length(); i++)
    if (!isDigit(parts[3][i])) return false;
  parts[2].trim();
  if (parts[2].length() == 0 || parts[2].length() > 10) return false;
  strncpy(out.line1, parts[0].c_str(), 16); out.line1[16] = '\0';
  strncpy(out.line2, parts[1].c_str(), 16); out.line2[16] = '\0';
  strncpy(out.beep, parts[2].c_str(), 11); out.beep[11] = '\0';
  out.messageId = parts[3].toInt();
  return true;
}

// Runs on its own core so a slow or dead network can never delay the local STOP warning.
void netTask(void*) {
  for (;;) {
    if (WiFi.status() != WL_CONNECTED) {
      WiFi.disconnect();
      WiFi.begin(NAV_WIFI_SSID, NAV_WIFI_PASSWORD);
      for (int i = 0; i < 20 && WiFi.status() != WL_CONNECTED; i++) vTaskDelay(pdMS_TO_TICKS(250));
      if (WiFi.status() != WL_CONNECTED) {
        Serial.println("WIFI: not connected");
        continue;
      }
    }
    const int cm = sharedDistance;
    String body;
    if (cm != INVALID_READING) {
      const int code = httpGet(String(NAV_SERVER_URL) + "/obstacle/" + cm, body);
      if (code != 200) Serial.printf("HTTP: /obstacle failed (%d)\n", code);   // never reported as success
    }
    // An invalid measurement is NOT sent. The backend then sees no fresh reading and stops navigation.
    const int code = httpGet(String(NAV_SERVER_URL) + "/device/text", body);
    Instruction fresh;
    if (code == 200 && parseInstruction(body, fresh)) {
      fresh.receivedAt = millis();
      portENTER_CRITICAL(&instructionLock);
      instruction = fresh;
      portEXIT_CRITICAL(&instructionLock);
    } else {
      Serial.printf("HTTP: /device/text failed (%d)\n", code);
    }
    vTaskDelay(pdMS_TO_TICKS(NET_INTERVAL_MS));
  }
}

bool readInstruction(Instruction& out) {
  portENTER_CRITICAL(&instructionLock);
  out = instruction;
  portEXIT_CRITICAL(&instructionLock);
  return out.receivedAt != 0 && millis() - out.receivedAt < NAV_LINK_TIMEOUT_MS;
}
#endif  // NAV_USE_WIFI

// ------------------------------------------------------------------ decide what to show and sound
long lastBeepMessageId = -1;

void updateOutputs(int distanceCm, uint32_t now) {
  char l2[17];
  if (distanceCm == INVALID_READING) {
    // Unknown is not safe: warn instead of showing "clear".
    showLines("Sensor error!", "No clear path");
    stopPattern();
    tone(Pins::buzzer, 500, 100);
    return;
  }
  if (distanceCm < STOP_DISTANCE_CM) {
    snprintf(l2, sizeof(l2), "Dist: %d cm", distanceCm);
    showLines("STOP! Obstacle", l2);
    stopPattern();
    tone(Pins::buzzer, 2000);
    return;
  }

#if NAV_USE_WIFI
  Instruction ins;
  const bool linkOk = readInstruction(ins);
  if (distanceCm < CAUTION_DISTANCE_CM) {
    snprintf(l2, sizeof(l2), "Careful %d cm", distanceCm);
    showLines(linkOk ? ins.line1 : "Caution ahead", l2);
    stopPattern();
    tone(Pins::buzzer, 1000, 100);
    return;
  }
  if (!linkOk) {
    snprintf(l2, sizeof(l2), "Dist: %d cm", distanceCm);
    showLines("NO NAV LINK", l2);
    stopPattern();
    noTone(Pins::buzzer);
    lastBeepMessageId = -1;
    return;
  }
  showLines(ins.line1, ins.line2);
  // Turn/arrive cues play once per new instruction; warn/emergency repeat while the backend keeps asking.
  const bool repeating = strcmp(ins.beep, "warn") == 0 || strcmp(ins.beep, "emergency") == 0;
  if (repeating) {
    if (activePattern == nullptr) startPattern(strcmp(ins.beep, "warn") == 0 ? PAT_WARN : PAT_EMERGENCY);
  } else if (ins.messageId != lastBeepMessageId) {
    lastBeepMessageId = ins.messageId;
    if (strcmp(ins.beep, "left") == 0) startPattern(PAT_LEFT);
    else if (strcmp(ins.beep, "right") == 0) startPattern(PAT_RIGHT);
    else if (strcmp(ins.beep, "arrive") == 0) startPattern(PAT_ARRIVE);
  }
#else
  // Serial transport: the LCD only shows the local distance warning (original behaviour).
  if (distanceCm < CAUTION_DISTANCE_CM) {
    snprintf(l2, sizeof(l2), "Careful %d cm", distanceCm);
    showLines("Caution ahead", l2);
    tone(Pins::buzzer, 1000, 100);
  } else {
    snprintf(l2, sizeof(l2), "Distance: %dcm", distanceCm);
    showLines("Path is clear", l2);
    noTone(Pins::buzzer);
  }
#endif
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
#if NAV_USE_WIFI
  lcd.print("WiFi starting");
  xTaskCreatePinnedToCore(netTask, "net", 8192, nullptr, 1, nullptr, 0);
#else
  lcd.print("Sensor starting");
#endif
  delay(800);
}

void loop() {
  const uint32_t now = millis();
  servicePattern(now);
  if (now - lastSampleAt < SAMPLE_INTERVAL_MS) {
    delay(5);
    return;
  }
  lastSampleAt = now;

  const int distanceCm = readDistanceCm();
#if NAV_USE_WIFI
  sharedDistance = distanceCm;
#endif
  updateOutputs(distanceCm, now);

  // Serial protocol for the host bridge (also useful as a debug log in WiFi mode).
  // ERR is deliberately not a valid distance and is never forwarded as clear.
  if (distanceCm == INVALID_READING) {
    Serial.println("ERR");
  } else {
    Serial.println(distanceCm);
  }
}
