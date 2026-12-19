from contextlib import ExitStack
from dataclasses import asdict
import time
import os
import json

from core.database import DEFAULT_DATABASE_PATH
from core.state_machine import CabinetStateMachine

from .weight_v2 import WeightMonitor
from .lcd import LCDDisplay
from .photo_recorder import PhotoRecorder
from .buzzer import Buzzer, GPIOBuzzerOutput


WEIGHT_THRESHOLD = 15.0
TICK_INTERVAL = 0.5
SAMPLE_TIMEOUT = 2.0
LOOP_INTERVAL = 0.05


# ====================
# 處理 B 回傳的系統事件
# ====================

def handle_updates(updates, lcd):

    for update in updates:

        print("=" * 30)
        print(json.dumps(
            asdict(update),
            ensure_ascii=False,
            indent=4
        ), flush=True)

        kind = update.kind

        if kind == "taking":
            lcd.display(
                f"Hello User {update.user_id}",
                "15s take/return"
            )

        elif kind == "purchased":
            count = len(update.product_names)

            lcd.display(
                f"Purchased: {count}",
                f"Total: ${update.amount}"
            )

        elif kind == "returned":
            lcd.display(f"Returned: {len(update.product_names)}", f"Refund: ${update.amount}")

        elif kind == "alert_restored":
            lcd.display("Item restored", "No charge")

        elif kind == "alert":
            lcd.display(
                "WARNING!",
                "Unauthorized"
            )

        elif kind == "unclaimed":
            lcd.display(
                "Stock deducted" if update.product_names else "Loss review",
                f"Event: {update.event_id}"
            )

        elif kind == "pending_review":
            lcd.display(
                "Review Required",
                f"Event: {update.event_id}"
            )

        elif kind == "unknown_card":
            lcd.display(
                "Unknown Card",
                "Access Denied"
            )

        elif kind == "weight_unavailable":
            lcd.display(
                "Scale Not Ready",
                "Please wait"
            )

        elif kind == "no_purchase":
            lcd.display(
                "No Purchase",
                "Please Scan Card"
            )

        elif kind == "weight_increased":
            lcd.display(
                "Weight Increased",
                "Check Stock"
            )


# ====================
# 正式硬體執行入口
# ====================

def run(
    database_path=DEFAULT_DATABASE_PATH,
    photo_dir=None
):

    if photo_dir is None:
        from web.config import PHOTO_DIR
        photo_dir = PHOTO_DIR

    machine = CabinetStateMachine(
        database_path=database_path,
        weight_change_threshold_g=WEIGHT_THRESHOLD
    )

    try:

        with ExitStack() as stack:

            photos = PhotoRecorder(
                database_path=database_path,
                photo_dir=photo_dir
            )

            stack.callback(photos.close)

            import os

            if os.getenv("BUZZER_ENABLED", "0") == "1":
                buzzer_output = GPIOBuzzerOutput(pin=17)
                stack.callback(buzzer_output.close)
                buzzer = Buzzer(output=buzzer_output)
                print("[Buzzer] GPIO17 enabled")
            else:
                buzzer = Buzzer()
                print("[Buzzer] Mock mode")

            stack.callback(buzzer.close)

            def dispatch(updates, lcd):

                for update in updates:

                    if update.kind == "alert":
                        buzzer.alert(duration=10)
                        photos.capture_event(
                            update.event_id
                        )

                handle_updates(updates, lcd)

                if machine.state != "alert":
                    buzzer.stop()

            lcd = LCDDisplay()
            stack.callback(lcd.close)

            rfid = None

            if os.getenv("RFID_ENABLED", "1") == "1":
                from .rfid import RFIDReader

                rfid = RFIDReader()
                stack.callback(rfid.close)

                print("[RFID] Enabled", flush=True)

            else:
                print("[RFID] Disabled", flush=True)

            demo_socket = None

            if os.getenv("DEMO_SCAN", "0") == "1":
                import socket
                from pathlib import Path

                if rfid is not None:
                    raise RuntimeError(
                        "Demo mode requires RFID disabled"
                    )

                demo_dir = Path.home() / ".cache" / "snack-demo"
                demo_dir.mkdir(parents=True, exist_ok=True)
                demo_dir.chmod(0o700)

                socket_path = demo_dir / "scan.sock"

                demo_socket = socket.socket(
                    socket.AF_UNIX, socket.SOCK_DGRAM
                )
                stack.callback(demo_socket.close)
                demo_socket.bind(str(socket_path))
                stack.callback(socket_path.unlink, missing_ok=True)
                demo_socket.setblocking(False)

                print("[Demo] Local card simulation enabled")

            monitor = WeightMonitor()
            stack.callback(monitor.stop)

            lcd.display(
                "Initializing",
                "Please wait"
            )

            # 使用既有校正資料，不重新歸零
            monitor.start(reset_zero=False)

            last_sample_time = None
            next_tick = time.monotonic()
            scale_ready = False

            print("智慧零食櫃硬體系統啟動")

            while True:

                photos.poll()
                buzzer.poll()

                now = time.monotonic()

                # ====================
                # 接收重量監測錯誤
                # 清除舊版商品辨識事件
                # ====================

                while True:

                    event = monitor.get_event()

                    if event is None:
                        break

                    if event["event"] == "error":

                        lcd.display(
                            "Sensor Error",
                            "Check HX711"
                        )

                        raise RuntimeError(
                            event["message"]
                        )

                # ====================
                # 即時重量傳送給 B
                # ====================

                sample = monitor.get_latest_sample()

                fresh = (
                    sample is not None
                    and now - sample["sample_time"]
                    < SAMPLE_TIMEOUT
                )

                if fresh:

                    sample_time = sample["sample_time"]

                    if sample_time != last_sample_time:

                        last_sample_time = sample_time

                        updates = machine.observe_weight(
                            sample["weight_g"],
                            stable=sample["stable"]
                        )

                        dispatch(updates, lcd)

                    if not scale_ready and sample["stable"]:

                        scale_ready = True

                        print(
                            "秤重初始化完成：",
                            sample["weight_g"],
                            "g"
                        )

                        if machine.state == "idle":
                            lcd.display(
                                "Snack Cabinet",
                                "Please Scan Card"
                            )

                elif scale_ready:

                    scale_ready = False

                    dispatch(
                        machine.observe_weight(
                            None,
                            stable=False
                        ),
                        lcd
                    )

                    lcd.display(
                        "Scale Offline",
                        "Please wait"
                    )

                # ====================
                # RFID 讀卡
                # ====================

                if rfid is not None and scale_ready and fresh:

                    card = rfid.get_event()

                    if card is not None:

                        uid = str(card["card_uid"])

                        print(
                            f"RFID UID: {uid}",
                            flush=True
                        )

                        updates = machine.scan_card(uid)

                        dispatch(updates, lcd)

                # ====================
                # 狀態機計時
                # ====================

                if demo_socket is not None:
                    try:
                        data = demo_socket.recv(128)
                    except BlockingIOError:
                        data = None

                    if data is not None:
                        uid = data.decode(
                            "ascii", errors="ignore"
                        ).strip()

                        if not uid.isdigit() or len(uid) > 20:
                            print("[Demo] Invalid UID")
                        elif scale_ready and fresh and sample["stable"]:
                            print(f"[Demo] RFID UID: {uid}", flush=True)
                            dispatch(machine.scan_card(uid), lcd)
                        else:
                            print("[Demo] Scale not ready", flush=True)

                if now >= next_tick:

                    dispatch(
                        machine.tick(),
                        lcd
                    )

                    next_tick = now + TICK_INTERVAL

                time.sleep(LOOP_INTERVAL)

    except KeyboardInterrupt:
        print("\n硬體系統正常停止")
