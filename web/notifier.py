"""通知程式：每隔幾秒檢查 B 的資料庫有沒有新狀況，推播到 LINE。

    python notifier.py          # 持續執行
    python notifier.py --once   # 只處理一輪
"""
import sys
import time
import traceback

import db
import line_client
from config import DRY_RUN, NOTIFY_TAKE, POLL_INTERVAL
from messages import expire_stale_session, notification_messages


def process_once() -> int:
    if expire_stale_session():
        print("登錄流程逾時，已自動取消並恢復正常記帳")
    db.clear_restocked_low_stock()

    handled = 0
    for item in db.pending_notifications(include_tx=True):
        msgs = [] if (item["source"] == "tx" and not NOTIFY_TAKE) else notification_messages(item)
        try:
            if msgs:
                line_client.push(msgs)
        except Exception:
            traceback.print_exc()  # 推播失敗先不標記，下一輪再試
            continue
        db.mark_notified(item["source"], item["id"], item["status"])
        handled += 1
    return handled


def main() -> None:
    db.init_db()
    mode = "乾跑模式（只印在終端機）" if DRY_RUN else "LINE 推播模式"
    print(f"通知程式啟動：{mode}，資料庫：{db.DB_PATH}")
    if "--once" in sys.argv:
        print(f"處理了 {process_once()} 筆")
        return
    while True:
        try:
            process_once()
        except Exception:
            traceback.print_exc()
        time.sleep(POLL_INTERVAL)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\n已停止")
