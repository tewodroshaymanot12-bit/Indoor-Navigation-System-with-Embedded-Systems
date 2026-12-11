import serial
import requests

PORT = "COM6"
SERVER = "http://127.0.0.1:5000"

try:
    ser = serial.Serial(PORT, 9600, timeout=1)
except Exception as e:
    print("Cannot open", PORT, "-", e)
    raise 

print("Bridge running. Reading from", PORT)
last = None

while True:
    line = ser.readline().decode(errors="ignore").strip()
    if line.isdigit():
        cm = int(line)
        if cm != last:
            try:
                requests.get(SERVER + "/obstacle/" + str(cm), timeout=2)
                print("Distance", cm, "cm sent to the server")
                last = cm
            except Exception as e:
                print("Cannot reach the server:", e)

SystemExit