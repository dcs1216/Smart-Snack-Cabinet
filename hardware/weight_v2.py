
import RPi.GPIO as GPIO
from hx711 import HX711
from statistics import median
from collections import deque, Counter
from pathlib import Path
from .recognition import identify_products
from threading import Thread, Event
from queue import Queue, Empty
from datetime import datetime
import json
import time
import sys

# ====================
# 基本設定
# ====================

SCALE = 200.0

STABLE_RANGE = 2.0
STABLE_COUNT = 5
MIN_CHANGE = 5.0
SAMPLE_INTERVAL = 0.05
MAX_FAILURES = 5

CALIBRATION_PATH = (
    Path(__file__).parent / "calibration.json"
)


class WeightMonitor:

    def __init__(self):
        self.history = deque(maxlen=STABLE_COUNT)
        self.events = Queue()
        self.stop_flag = Event()

        self.offset = 0
        self.scale = SCALE
        self.previous_weight = None
        self.thread = None
        self.latest_sample = None

    # ====================
    # 硬體初始化
    # ====================

    def init_sensor(self):
        GPIO.setmode(GPIO.BCM)

        self.hx = HX711(
            dout_pin=5,
            pd_sck_pin=6,
            channel='A',
            gain=64
        )

        self.hx.reset()

    def read_raw(self, samples=3):
        data = self.hx.get_raw_data(samples)

        if not data:
            raise RuntimeError("HX711 讀取失敗")

        return median(data)

    # ====================
    # 校正參數管理
    # ====================

    def save_calibration(self):
        data = {
            "offset": self.offset,
            "scale": self.scale
        }

        CALIBRATION_PATH.write_text(
            json.dumps(data, indent=4),
            encoding="utf-8"
        )

    def load_calibration(self):
        data = json.loads(
            CALIBRATION_PATH.read_text(
                encoding="utf-8"
            )
        )

        self.offset = float(data["offset"])
        self.scale = float(data["scale"])

        if self.scale == 0:
            raise ValueError("校正係數不能為零")

    def tare(self):
        self.offset = self.read_raw(15)
        self.history.clear()
        self.save_calibration()

    # ====================
    # 重量讀取與穩定判斷
    # ====================

    def read_weight(self):
        raw = self.read_raw()

        return (raw - self.offset) / self.scale

    def is_stable(self, weight):
        self.history.append(weight)

        if len(self.history) < STABLE_COUNT:
            return False

        return (
            max(self.history) - min(self.history)
            <= STABLE_RANGE
        )

    # ====================
    # 商品辨識事件
    # ====================

    def create_event(self, diff, current):

        candidates = identify_products(abs(diff))

        event = {
            "event": "removal" if diff < 0 else "restock",
            "weight": round(abs(diff), 2),
            "current_weight": round(current, 2),
            "timestamp": datetime.now().isoformat(),
            "status": "unknown",
            "items": [],
            "total_price": None,
            "candidates": []
        }

        for result in candidates:

            counts = Counter(
                p["id"] for p in result["products"]
            )

            items = []

            for pid, quantity in counts.items():

                product = next(
                    p for p in result["products"]
                    if p["id"] == pid
                )

                items.append({
                    "product_id": pid,
                    "name": product["name"],
                    "quantity": quantity,
                    "unit_price": product["price"]
                })

            event["candidates"].append({
                "items": items,
                "expected_weight": result["weight"],
                "price": result["price"],
                "error_percent": round(
                    result["error"] * 100, 2
                )
            })

        if len(candidates) == 1:

            result = event["candidates"][0]

            event["status"] = "confirmed"
            event["items"] = result["items"]

            event["total_price"] = (
                result["price"] if diff < 0 else 0
            )

        elif len(candidates) > 1:
            event["status"] = "ambiguous"

        return event

    # ====================
    # 背景秤重監測
    # ====================

    def run(self, reset_zero=False):

        failures = 0

        try:
            self.init_sensor()

            if reset_zero:
                time.sleep(2)
                self.tare()
            else:
                self.load_calibration()

            while not self.stop_flag.is_set():

                try:
                    weight = self.read_weight()
                    failures = 0

                except Exception as error:

                    self.latest_sample = None

                    failures += 1
                    self.history.clear()

                    if failures >= MAX_FAILURES:
                        raise RuntimeError(
                            f"連續讀取失敗：{error}"
                        )

                    self.stop_flag.wait(0.2)
                    continue

                stable = self.is_stable(weight)

                self.latest_sample = {
                    "weight_g": round(
                        median(self.history)
                        if stable else weight,
                        2
                    ),
                    "stable": stable,
                    "sample_time": time.monotonic()
                }

                if stable:

                    current = median(self.history)

                    if self.previous_weight is None:

                        self.previous_weight = current

                        self.events.put({
                            "event": "ready",
                            "current_weight": round(
                                current, 2
                            )
                        })

                    else:

                        diff = (
                            current - self.previous_weight
                        )

                        if abs(diff) >= MIN_CHANGE:

                            event = self.create_event(
                                diff, current
                            )

                            self.events.put(event)

                            self.previous_weight = current

                self.stop_flag.wait(SAMPLE_INTERVAL)

        except Exception as error:

            self.events.put({
                "event": "error",
                "message": str(error)
            })

        finally:
            self.latest_sample = None
            GPIO.cleanup((5, 6))

    # ====================
    # 提供其他組員呼叫
    # ====================

    def start(self, reset_zero=False):

        if self.thread and self.thread.is_alive():
            raise RuntimeError("秤重系統已經啟動")

        self.latest_sample = None
        self.stop_flag.clear()
        self.history.clear()
        self.previous_weight = None

        self.thread = Thread(
            target=self.run,
            args=(reset_zero,),
            daemon=True
        )

        self.thread.start()

    def get_latest_sample(self):
        sample = self.latest_sample
        return sample.copy() if sample else None

    def get_event(self):

        try:
            return self.events.get_nowait()

        except Empty:
            return None

    def stop(self):
        self.stop_flag.set()

        if self.thread:
            self.thread.join(timeout=2)

    # ====================


# 獨立執行測試
if __name__ == "__main__":

    monitor = WeightMonitor()

    reset_zero = (
        "--tare" in sys.argv
        or not CALIBRATION_PATH.exists()
    )

    if reset_zero:

        input(
            "請清空電子秤，按 Enter 歸零："
        )

    print("正在初始化，請勿操作電子秤")

    monitor.start(reset_zero=reset_zero)

    try:

        while True:

            event = monitor.get_event()

            if event is not None:

                print("====================")

                print(json.dumps(
                    event,
                    ensure_ascii=False,
                    indent=4
                ))

                print("====================")

                if event["event"] == "error":
                    break

            time.sleep(0.05)

    except KeyboardInterrupt:
        print("\n系統停止")

    finally:
        monitor.stop()
