import time


class Buzzer:

    def __init__(self, output=None):
        self.output = output or self.mock_output
        self.started_at = None
        self.deadline = None
        self.is_on = False

    def mock_output(self, enabled):
        print(
            "[Buzzer] ON" if enabled
            else "[Buzzer] OFF",
            flush=True
        )

    def set_output(self, enabled):
        if enabled != self.is_on:
            self.output(enabled)
            self.is_on = enabled

    def alert(self, duration=10):
        self.started_at = time.monotonic()
        self.deadline = self.started_at + duration
        self.set_output(True)

    def poll(self):
        if self.deadline is None:
            return

        now = time.monotonic()

        if now >= self.deadline:
            self.stop()
            return

        elapsed = now - self.started_at

        enabled = (elapsed % 1.0) < 0.5

        self.set_output(enabled)

    def stop(self):
        self.started_at = None
        self.deadline = None
        self.set_output(False)

    def close(self):
        self.stop()



class GPIOBuzzerOutput:

    def __init__(self, pin=17):
        import RPi.GPIO as GPIO

        self.GPIO = GPIO
        self.pin = pin
        self.closed = False

        GPIO.setmode(GPIO.BCM)
        GPIO.setup(pin, GPIO.OUT, initial=GPIO.LOW)

    def __call__(self, enabled):
        if self.closed:
            return

        self.GPIO.output(
            self.pin,
            self.GPIO.HIGH if enabled else self.GPIO.LOW
        )

        print(
            "[Buzzer] ON" if enabled else "[Buzzer] OFF",
            flush=True
        )

    def close(self):
        if self.closed:
            return

        try:
            self.GPIO.output(self.pin, self.GPIO.LOW)
        finally:
            self.GPIO.cleanup(self.pin)
            self.closed = True


if __name__ == "__main__":
    buzzer = Buzzer()

    try:
        print("開始警報模擬測試")

        buzzer.alert(duration=10)

        while buzzer.deadline is not None:
            buzzer.poll()
            time.sleep(0.05)

        print("警報期限結束")

    except KeyboardInterrupt:
        print("手動停止")

    finally:
        buzzer.close()
