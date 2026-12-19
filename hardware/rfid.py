from mfrc522 import MFRC522, SimpleMFRC522
import RPi.GPIO as GPIO
from datetime import datetime
import time
import json


RST_PIN = 25
RELEASE_TIME = 1.5

# RFID 憑證與使用者對應
CARD_USERS = {
    935431702273: 1,
    11763517329: 1,

    490483156821: 2,
    575075190592: 2,

    695733257908: 3,
    247711073832: 3
}

USER_NAMES = {
    1: "User 1",
    2: "User 2",
    3: "User 3"
}


# 統一使用 BCM 腳位編號
class BCMCardReader(SimpleMFRC522):

    def __init__(self):
        self.READER = MFRC522(
            bus=0,
            device=0,
            pin_mode=GPIO.BCM,
            pin_rst=RST_PIN
        )


class RFIDReader:

    def __init__(self):
        self.reader = BCMCardReader()
        self.last_seen_by_identity = {}

    # ====================
    # 讀取卡片事件
    # ====================

    def get_event(self):

        uid = self.reader.read_id_no_block()
        now = time.monotonic()

        # 清除已離開感應區的身分紀錄
        self.last_seen_by_identity = {
            key: seen
            for key, seen in self.last_seen_by_identity.items()
            if now - seen < RELEASE_TIME
        }

        if uid is None:
            return None

        user_id = CARD_USERS.get(uid)

        # 已註冊卡片以使用者為單位防止重複感應
        # 未註冊卡片則以 UID 為單位
        if user_id is not None:
            identity = ("user", user_id)
        else:
            identity = ("card", uid)

        already_seen = identity in self.last_seen_by_identity

        self.last_seen_by_identity[identity] = now

        if already_seen:
            return None

        # 未註冊卡片
        if user_id is None:
            return {
                "event": "rfid_scan",
                "status": "unknown",
                "card_uid": str(uid),
                "user_id": None,
                "user_name": None,
                "timestamp": datetime.now().isoformat()
            }

        # 已註冊卡片
        return {
            "event": "rfid_scan",
            "status": "confirmed",
            "card_uid": str(uid),
            "user_id": user_id,
            "user_name": USER_NAMES[user_id],
            "timestamp": datetime.now().isoformat()
        }

    # ====================
    # 結束通訊
    # ====================

    def close(self):
        try:
            self.reader.READER.spi.close()
        finally:
            GPIO.cleanup(RST_PIN)


# ====================
# 獨立執行測試
# ====================

if __name__ == "__main__":

    rfid = RFIDReader()

    try:
        print("RFID 系統已啟動")
        print("請感應卡片，按 Ctrl+C 結束")

        while True:

            event = rfid.get_event()

            if event is not None:
                print("=" * 30)
                print(json.dumps(
                    event,
                    ensure_ascii=False,
                    indent=4
                ))

            time.sleep(0.05)

    except KeyboardInterrupt:
        print("\nRFID 測試停止")

    finally:
        rfid.close()
