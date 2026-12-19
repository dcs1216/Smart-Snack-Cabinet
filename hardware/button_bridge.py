import RPi.GPIO as GPIO
import socket
import time
from pathlib import Path

BUTTONS = {
    23: ("User 1", b"935431702273"),
    24: ("User 2", b"490483156821"),
    27: ("User 3", b"695733257908"),
}

SOCKET_PATH = Path.home() / ".cache/snack-demo/scan.sock"

GPIO.setmode(GPIO.BCM)

for pin in BUTTONS:
    GPIO.setup(pin, GPIO.IN, pull_up_down=GPIO.PUD_UP)

last = {pin: GPIO.input(pin) for pin in BUTTONS}
raw = last.copy()
changed_at = {pin: time.monotonic() for pin in BUTTONS}

print("三位使用者按鈕控制已啟動", flush=True)

try:
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as s:
        s.settimeout(0.2)

        while True:
            now = time.monotonic()

            for pin, (name, uid) in BUTTONS.items():
                current = GPIO.input(pin)

                if current != raw[pin]:
                    raw[pin] = current
                    changed_at[pin] = now

                if current != last[pin] and now - changed_at[pin] >= 0.05:
                    last[pin] = current

                    if current == GPIO.LOW:
                        try:
                            s.sendto(uid, str(SOCKET_PATH))
                            print(f"{name} 授權請求已送出", flush=True)
                        except OSError as e:
                            print(f"{name} 傳送失敗：{e}", flush=True)

            time.sleep(0.01)

except KeyboardInterrupt:
    pass

finally:
    GPIO.cleanup(list(BUTTONS))
