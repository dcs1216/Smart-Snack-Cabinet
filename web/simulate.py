"""模擬器：用 B 真正的 CabinetStateMachine 產生資料，等 A 的硬體好了就不需要它。

    python simulate.py reset                  # 重建測試資料庫，商品與交易從 0 開始
    python simulate.py buy "零食名稱" 王宇崴   # 刷卡拿一包已登錄的零食
    python simulate.py theft "零食名稱"       # 沒刷卡被拿走，10 秒沒人自首 → 偷吃
    python simulate.py confess "零食名稱" 陳帝通  # 沒刷卡被拿走，但有人按按鈕自首
    python simulate.py review 王宇崴          # 刷卡拿了辨識不出來的東西 → 待確認
    python simulate.py live                   # 每 8 秒隨機一種情況
    python simulate.py scale                  # 假秤：手動改重量（模擬 B 寫 scale_state）

注意：模擬器會直接寫入 DB_PATH 指向的資料庫，請只在測試用資料庫使用。
"""
import random
import struct
import sys
import time
import zlib
from contextlib import closing

import db
from config import DB_PATH, PHOTO_DIR

USERS = [("莊愷鴻", "A1B2C3D4", "btn1"), ("陳帝通", "B2C3D4E5", "btn2"), ("王宇崴", "C3D4E5F6", "btn3")]
START_WEIGHT = 2000.0


class FakeClock:
    """讓 10 秒的取用／自首時間瞬間跑完。"""

    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t

    def advance(self, seconds: float):
        self.t += seconds


def _machine():
    from core.state_machine import CabinetStateMachine

    clock = FakeClock()
    sm = CabinetStateMachine(database_path=DB_PATH, clock=clock)
    sm.observe_weight(db.get_scale()["weight_g"], stable=True)  # 先告訴它目前重量
    return sm, clock


def _set_weight(sm, weight: float):
    return sm.observe_weight(weight, stable=True)


def _user(name: str):
    for u in USERS:
        if u[0] == name:
            return u
    raise SystemExit(f"沒有這個使用者：{name}（可用：{'、'.join(u[0] for u in USERS)}）")


def _product(name: str) -> dict:
    product = db.find_product(name)
    if product:
        return product
    names = "、".join(product["name"] for product in db.products())
    if not names:
        raise SystemExit("商品清單是空的，請先用 LINE「新增零食」登錄品項。")
    raise SystemExit(f"沒有這個零食：{name}（可用：{names}）")


def _print(updates):
    for u in updates:
        detail = "、".join(u.product_names) if u.product_names else ""
        print(f"  → {u.kind} {u.user_name or ''} {detail} {u.amount if u.amount is not None else ''}".rstrip())


def _sample_png(path):
    w, h = 320, 240
    raw = b"".join(b"\x00" + bytes((232, 98, 44)) * w for _ in range(h))

    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
                     + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def _attach_photo(event_id: int):
    """模擬 A：偷吃時拍照並把檔名寫進 events.photo_path。"""
    PHOTO_DIR.mkdir(parents=True, exist_ok=True)
    name = f"theft_{event_id}.png"
    _sample_png(PHOTO_DIR / name)
    db._execute("UPDATE events SET photo_path = ? WHERE id = ?", (name, event_id))


# ---------- 情境 ----------

def buy(product_name: str, user_name: str):
    sm, clock = _machine()
    p, u = _product(product_name), _user(user_name)
    print(f"{user_name} 刷卡拿 {product_name}")
    _print(sm.scan_card(u[1]))
    _set_weight(sm, db.get_scale()["weight_g"] - p["unit_weight_g"])
    clock.advance(11)
    _print(sm.tick())


def theft(product_name: str, confess_by: str | None = None):
    sm, clock = _machine()
    p = _product(product_name)
    print(f"沒刷卡就拿走 {product_name}")
    updates = _set_weight(sm, db.get_scale()["weight_g"] - p["unit_weight_g"])
    _print(updates)
    alert = next((x for x in updates if x.kind == "alert"), None)
    if alert:
        _attach_photo(alert.event_id)
    if confess_by:
        print(f"{confess_by} 按按鈕自首")
        _print(sm.press_button(_user(confess_by)[2]))
    else:
        clock.advance(11)
        _print(sm.tick())


def review(user_name: str):
    sm, clock = _machine()
    u = _user(user_name)
    print(f"{user_name} 刷卡拿了一個辨識不出來的東西（13 g）")
    _print(sm.scan_card(u[1]))
    _set_weight(sm, db.get_scale()["weight_g"] - 13)
    clock.advance(11)
    _print(sm.tick())


def reset():
    for suffix in ("", "-wal", "-shm"):
        f = DB_PATH.with_name(DB_PATH.name + suffix)
        if f.exists():
            f.unlink()
    db.init_db()
    with closing(db.connect()) as conn, conn:
        conn.executemany("INSERT INTO users (name, rfid_uid, button_id) VALUES (?, ?, ?)", USERS)
    db.set_scale(START_WEIGHT)
    print(f"\n✅ 已建立測試資料庫：{DB_PATH}")


def live(every: float = 8):
    print(f"每 {every} 秒隨機產生一種情況，Ctrl+C 結束")
    while True:
        in_stock = [product["name"] for product in db.products() if product["stock_quantity"] > 0]
        if not in_stock:
            raise SystemExit("目前沒有可用庫存，請先用 LINE「新增零食」或補貨。")
        r = random.random()
        name, user = random.choice(in_stock), random.choice(USERS)[0]
        if r < 0.65:
            buy(name, user)
        elif r < 0.8:
            theft(name)
        elif r < 0.92:
            theft(name, confess_by=user)
        else:
            review(user)
        time.sleep(every)


def scale():
    import threading

    def heartbeat():
        # 真正的 B 會一直回報重量；這裡每 5 秒重寫一次，讓 C 知道秤在線上
        while True:
            db.set_scale(db.get_scale()["weight_g"])
            time.sleep(5)

    threading.Thread(target=heartbeat, daemon=True).start()
    print("假秤：輸入 +52（放上）、-52（拿走）、=1500（設定總重）、Enter 看狀態、q 離開")
    while True:
        s = db.get_scale()
        mode = "登錄模式（暫停記帳）" if s["mode"] == "register" else "正常"
        cmd = input(f"⚖️ {s['weight_g']} g｜{mode} > ").strip()
        if cmd in ("q", "quit", "exit"):
            break
        if not cmd:
            continue
        try:
            db.set_scale(max(float(cmd[1:]) if cmd.startswith("=") else s["weight_g"] + float(cmd), 0))
        except ValueError:
            print("看不懂，請輸入像 +52、-52、=1500")


if __name__ == "__main__":
    args = sys.argv[1:]
    try:
        if not args:
            print(__doc__)
        elif args[0] == "reset":
            reset()
        else:
            db.init_db()
            if args[0] == "buy" and len(args) == 3:
                buy(args[1], args[2])
            elif args[0] == "theft" and len(args) == 2:
                theft(args[1])
            elif args[0] == "confess" and len(args) == 3:
                theft(args[1], confess_by=args[2])
            elif args[0] == "review" and len(args) == 2:
                review(args[1])
            elif args[0] == "live":
                live(float(args[1]) if len(args) > 1 else 8)
            elif args[0] == "scale":
                scale()
            else:
                print(__doc__)
    except (KeyboardInterrupt, EOFError):
        print("\n已停止")
