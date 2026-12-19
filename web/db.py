"""C 的資料庫存取：讀 B 的表，寫 C 自己的 c_ 表。

B 的時間是 UTC（結尾 Z），這裡一律用 SQL 的 '+8 hours' 轉成台灣時間。
"""
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from config import DB_PATH, TW

C_SCHEMA = Path(__file__).with_name("c_schema.sql")
TW_MONTH = "strftime('%Y-%m', {col}, '+8 hours')"
TW_TIME = "strftime('%Y-%m-%d %H:%M', {col}, '+8 hours')"


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, timeout=5)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def _rows(sql: str, params=()) -> list[dict]:
    conn = connect()
    try:
        return [dict(r) for r in conn.execute(sql, params)]
    finally:
        conn.close()


def _one(sql: str, params=()) -> dict | None:
    rows = _rows(sql, params)
    return rows[0] if rows else None


def _execute(sql: str, params=()) -> int:
    conn = connect()
    try:
        cur = conn.execute(sql, params)
        conn.commit()
        return cur.rowcount
    finally:
        conn.close()


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def current_month() -> str:
    return datetime.now(TW).strftime("%Y-%m")


# ---------- 初始化 ----------

def init_db() -> None:
    """先用 B 的 initialize_database 建 B 的表，再建 C 自己的表。"""
    from core.database import initialize_database

    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    initialize_database(DB_PATH)

    conn = connect()
    try:
        first_time = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'c_notifications'"
        ).fetchone() is None
        conn.execute("PRAGMA journal_mode = WAL")  # B 寫入時 C 仍能讀
        conn.executescript(C_SCHEMA.read_text(encoding="utf-8"))
        conn.commit()
    finally:
        conn.close()

    if first_time:
        # 第一次接上既有資料庫：舊事件視為已通知，避免一次狂發一堆 LINE
        for item in pending_notifications(include_tx=True):
            mark_notified(item["source"], item["id"], item["status"])


# ---------- 帳務 ----------

def balances(month: str) -> list[dict]:
    return _rows(
        f"""
        WITH net AS (
            SELECT t.user_id, ti.quantity-COALESCE(SUM(ri.quantity),0) AS qty,
                   (ti.quantity-COALESCE(SUM(ri.quantity),0))*ti.unit_price AS amount
            FROM transactions t JOIN transaction_items ti ON ti.transaction_id=t.id
            LEFT JOIN return_items ri ON ri.transaction_id=ti.transaction_id AND ri.product_id=ti.product_id
            WHERE {TW_MONTH.format(col='t.occurred_at')}=?
            GROUP BY ti.transaction_id,ti.product_id
        )
        SELECT u.id AS user_id,u.name,COALESCE(SUM(net.amount),0) AS owed,
               COALESCE(SUM(net.qty),0) AS items,
               (SELECT COUNT(*) FROM events e JOIN transactions t ON t.event_id=e.id
                WHERE t.user_id=u.id AND e.event_type='unauthorized_removal'
                  AND {TW_MONTH.format(col='e.occurred_at')}=?) AS thefts
        FROM users u LEFT JOIN net ON net.user_id=u.id GROUP BY u.id
        ORDER BY owed DESC,u.id
        """, (month,month))


def unclaimed_thefts(month: str) -> dict:
    return _one(
        f"""
        SELECT COUNT(*) AS count, COALESCE(ROUND(SUM(weight_diff_g), 1), 0) AS weight_g
        FROM events
        WHERE event_type = 'unauthorized_removal' AND status = 'unclaimed'
          AND {TW_MONTH.format(col='occurred_at')} = ?
        """,
        (month,),
    )


def user_bill(user_id: int, month: str) -> list[dict]:
    return _rows(
        f"""
        WITH net AS (
            SELECT ti.product_id, ti.quantity-COALESCE(SUM(ri.quantity),0) AS qty,
                   (ti.quantity-COALESCE(SUM(ri.quantity),0))*ti.unit_price AS amount
            FROM transactions t JOIN transaction_items ti ON ti.transaction_id=t.id
            LEFT JOIN return_items ri ON ri.transaction_id=ti.transaction_id AND ri.product_id=ti.product_id
            WHERE t.user_id=? AND {TW_MONTH.format(col='t.occurred_at')}=?
            GROUP BY ti.transaction_id,ti.product_id
        )
        SELECT p.name AS product,SUM(net.qty) AS qty,SUM(net.amount) AS amount
        FROM net JOIN products p ON p.id=net.product_id GROUP BY p.id
        HAVING SUM(net.qty)>0 ORDER BY amount DESC
        """, (user_id,month))


def popular_products(month: str) -> list[dict]:
    return _rows(
        f"""
        SELECT p.name, SUM(ti.quantity) AS qty
        FROM transactions t
        JOIN transaction_items ti ON ti.transaction_id = t.id
        JOIN products p ON p.id = ti.product_id
        WHERE {TW_MONTH.format(col='t.occurred_at')} = ?
        GROUP BY p.id
        ORDER BY qty DESC
        """,
        (month,),
    )


def products() -> list[dict]:
    return _rows("SELECT id, name, unit_weight_g, unit_price, stock_quantity FROM products ORDER BY id")


def find_product(name: str) -> dict | None:
    return _one("SELECT * FROM products WHERE name = ?", (name,))


def users() -> list[dict]:
    return _rows("SELECT id, name FROM users ORDER BY id")


# ---------- 最近紀錄（合併交易與事件） ----------

def _items_text(transaction_id: int) -> str:
    rows = _rows(
        """SELECT p.name, ti.quantity FROM transaction_items ti
           JOIN products p ON p.id = ti.product_id WHERE ti.transaction_id = ?""",
        (transaction_id,),
    )
    return "、".join(f"{r['name']}×{r['quantity']}" for r in rows)


def event_label(event_type: str, status: str, user_id, reason: str | None = None) -> str:
    if reason == "loss_returned":
        return "異常商品已歸還"
    if reason == "restored_before_timeout":
        return "警報期間已放回"
    if reason == "loss_recorded":
        return "未認領／已扣庫存"
    if (reason or "").startswith("loss_"):
        return "庫存損失待確認"
    if reason == "return_confirmed":
        return "歸還已確認"
    if (reason or "").startswith("return_"):
        return "歸還待確認"
    if reason == "dismissed_by_admin":
        return "已略過"
    if event_type == "unauthorized_removal":
        if status == "unclaimed":
            return "偷吃"
        if status == "resolved":
            return "自首"
        return "待確認" if user_id else "警報中"
    if event_type == "pending_review":
        return "待確認" if status == "pending" else "已確認"
    if event_type == "restock":
        return "補貨" if status == "resolved" else "補貨中"
    return event_type


def recent_activity(limit: int = 15) -> list[dict]:
    txs = _rows(
        f"""SELECT t.id, t.occurred_at, {TW_TIME.format(col='t.occurred_at')} AS tw_time,
                   t.total_amount, t.event_id, u.name AS user_name, e.event_type AS linked_type
            FROM transactions t JOIN users u ON u.id = t.user_id
            LEFT JOIN events e ON e.id = t.event_id
            ORDER BY t.occurred_at DESC LIMIT ?""",
        (limit,),
    )
    evs = _rows(
        f"""SELECT e.id, e.occurred_at, {TW_TIME.format(col='e.occurred_at')} AS tw_time,
                   e.event_type, e.status, e.user_id, e.weight_diff_g, e.reason, e.photo_path,
                   u.name AS user_name
            FROM events e LEFT JOIN users u ON u.id = e.user_id
            ORDER BY e.occurred_at DESC LIMIT ?""",
        (limit,),
    )
    out = []
    for t in txs:
        out.append({
            "key": f"tx-{t['id']}", "time": t["tw_time"], "sort": t["occurred_at"],
            "label": {None: "拿取", "unauthorized_removal": "自首結帳"}.get(t["linked_type"], "確認結帳"),
            "kind": "purchase",
            "user": t["user_name"], "detail": _items_text(t["id"]), "amount": t["total_amount"], "photo": None,
        })
    for e in evs:
        if e["event_type"] == "restock":
            detail = "、".join(
                f"{r['name']}×{r['quantity']}" for r in _rows(
                    "SELECT p.name, ri.quantity FROM restock_items ri JOIN products p ON p.id = ri.product_id WHERE ri.event_id = ?",
                    (e["id"],),
                )
            )
        else:
            delta = e["weight_diff_g"]
            detail = (f"重量{'增加' if delta < 0 else '減少'} {abs(round(delta,1))} g" if delta is not None else (e["reason"] or ""))
            loss = loss_details(e["id"])
            if loss["items"]:
                detail += f"｜{loss['items']}（{'已歸還' if e['reason']=='loss_returned' else '庫存損失'} {loss['amount']} 元）"
        label = event_label(e["event_type"], e["status"], e["user_id"], e["reason"])
        out.append({
            "key": f"ev-{e['id']}", "time": e["tw_time"], "sort": e["occurred_at"],
            "label": f"{label} #{e['id']}", "kind": e["event_type"],
            "user": e["user_name"] or ("不明人士" if e["event_type"] == "unauthorized_removal" else "—"),
            "detail": detail, "amount": None, "photo": photo_name(e["photo_path"]),
        })
    for r in _rows(f"""SELECT r.*,u.name AS user_name,{TW_TIME.format(col='r.occurred_at')} AS tw_time
                       FROM returns r JOIN users u ON u.id=r.user_id ORDER BY r.id DESC LIMIT ?""",(limit,)):
        out.append({"key":f"return-{r['id']}","time":r["tw_time"],"sort":r["occurred_at"],
                    "label":"歸還", "kind":"restock", "user":r["user_name"],
                    "detail":return_items_text(r["id"]),"amount":-r["total_refund"],"photo":None})
    out.sort(key=lambda r: r["sort"], reverse=True)
    return out[:limit]


def photo_name(photo_path: str | None) -> str | None:
    """B/A 可能存完整路徑或只存檔名；網頁統一用檔名到 PHOTO_DIR 找。"""
    return Path(photo_path).name if photo_path else None


# ---------- 待確認事件 ----------

def review_events() -> list[dict]:
    """辨識不出來、需要人工確認的事件（必須知道是誰拿的）。"""
    return _rows(
        f"""SELECT e.id, e.event_type, e.weight_diff_g, e.reason, u.id AS user_id, COALESCE(u.name, '不明人士') AS user_name,
                   {TW_TIME.format(col='e.occurred_at')} AS tw_time
            FROM events e LEFT JOIN users u ON u.id = e.user_id
            WHERE (e.status = 'pending' AND e.user_id IS NOT NULL AND e.event_type IN ('pending_review', 'unauthorized_removal'))
              OR (e.status='unclaimed' AND e.reason IN ('loss_unstable','loss_multiple_candidates','loss_no_candidate'))
            ORDER BY e.id"""
    )


def get_event(event_id: int) -> dict | None:
    return _one("SELECT * FROM events WHERE id = ?", (event_id,))


def dismiss_event(event_id: int) -> bool:
    """略過待確認事件（不記帳）。這是 C 少數會寫 B 的表的地方，需 B 同意。"""
    return _execute(
        "UPDATE events SET status = 'resolved', reason = 'dismissed_by_admin' "
        "WHERE id = ? AND status = 'pending' AND event_type IN ('pending_review', 'unauthorized_removal')",
        (event_id,),
    ) == 1


# ---------- 通知 ----------

def pending_notifications(include_tx: bool) -> list[dict]:
    """還沒推播過的事件。每筆都有 source / id / status 三個欄位當作去重的 key。"""
    items = _rows(
        f"""
        SELECT 'event' AS source, e.id, e.status, e.event_type, e.user_id, e.weight_diff_g, e.reason,
               e.photo_path, {TW_TIME.format(col='e.occurred_at')} AS tw_time, u.name AS user_name
        FROM events e LEFT JOIN users u ON u.id = e.user_id
        WHERE (
              (e.event_type = 'unauthorized_removal' AND e.status IN ('unclaimed', 'resolved'))
           OR (e.event_type = 'unauthorized_removal' AND e.status = 'pending' AND e.user_id IS NOT NULL)
           OR (e.event_type = 'pending_review' AND e.status = 'pending')
        )
          AND NOT EXISTS (SELECT 1 FROM c_notifications n
                          WHERE n.source = 'event' AND n.ref_id = e.id AND n.status = e.status)
        ORDER BY e.id
        """
    )
    items += _rows(f"""
        SELECT 'return' AS source,r.id,'done' AS status,r.total_refund,u.name AS user_name,
               {TW_TIME.format(col='r.occurred_at')} AS tw_time
        FROM returns r JOIN users u ON u.id=r.user_id
        WHERE NOT EXISTS (SELECT 1 FROM c_notifications n WHERE n.source='return' AND n.ref_id=r.id)
        ORDER BY r.id""")
    if include_tx:
        items += _rows(
            f"""
            SELECT 'tx' AS source, t.id, 'done' AS status, t.total_amount, t.event_id, u.name AS user_name,
                   {TW_TIME.format(col='t.occurred_at')} AS tw_time
            FROM transactions t JOIN users u ON u.id = t.user_id
            WHERE NOT EXISTS (SELECT 1 FROM c_notifications n
                              WHERE n.source = 'tx' AND n.ref_id = t.id)
            ORDER BY t.id
            """
        )
    items += _rows(
        """
        SELECT 'low_stock' AS source, p.id, 'low' AS status, p.name, p.stock_quantity
        FROM products p
        WHERE p.stock_quantity <= ?
          AND NOT EXISTS (SELECT 1 FROM c_notifications n
                          WHERE n.source = 'low_stock' AND n.ref_id = p.id)
        """,
        (_low_stock(),),
    )
    return items


def _low_stock() -> int:
    from config import LOW_STOCK
    return LOW_STOCK


def mark_notified(source: str, ref_id: int, status: str) -> None:
    _execute(
        "INSERT OR IGNORE INTO c_notifications (source, ref_id, status, notified_at) VALUES (?, ?, ?, ?)",
        (source, ref_id, status, utc_now()),
    )


def clear_restocked_low_stock() -> None:
    """補貨後庫存回升，就清掉低庫存的通知紀錄，下次快沒了才會再提醒。"""
    _execute(
        """DELETE FROM c_notifications WHERE source = 'low_stock'
           AND ref_id IN (SELECT id FROM products WHERE stock_quantity > ?)""",
        (_low_stock(),),
    )


def transaction_for_event(event_id: int) -> dict | None:
    t = _one("SELECT id, total_amount FROM transactions WHERE event_id = ?", (event_id,))
    if t:
        t["items"] = _items_text(t["id"])
    return t


def transaction_items_text(transaction_id: int) -> str:
    return _items_text(transaction_id)


# ---------- 秤與新增零食 ----------

def get_scale() -> dict:
    return _one("SELECT * FROM scale_state WHERE id = 1")


def scale_online(scale: dict) -> bool:
    from config import SCALE_STALE_SECONDS

    if not scale or not scale["updated_at"]:
        return False
    updated = datetime.fromisoformat(scale["updated_at"].replace("Z", "+00:00"))
    return (datetime.now(timezone.utc) - updated).total_seconds() <= SCALE_STALE_SECONDS


def set_scale(weight_g: float, stable: bool = True) -> None:
    """B（或模擬器）更新秤重。"""
    _execute(
        "UPDATE scale_state SET weight_g = ?, stable = ?, updated_at = ? WHERE id = 1",
        (round(float(weight_g), 1), int(stable), utc_now()),
    )


def set_mode(mode: str) -> None:
    _execute("UPDATE scale_state SET mode = ? WHERE id = 1", (mode,))


def get_session() -> dict | None:
    return _one("SELECT * FROM c_register_session WHERE id = 1")


def start_session(line_user_id: str, baseline_g: float) -> None:
    _execute(
        """INSERT OR REPLACE INTO c_register_session (id, line_user_id, step, baseline_g, measured_g, started_at)
           VALUES (1, ?, 'wait_place', ?, NULL, ?)""",
        (line_user_id, baseline_g, utc_now()),
    )
    set_mode("register")


def update_session(step: str, measured_g: float) -> None:
    _execute("UPDATE c_register_session SET step = ?, measured_g = ? WHERE id = 1", (step, measured_g))


def end_session() -> None:
    _execute("DELETE FROM c_register_session WHERE id = 1")
    set_mode("normal")


def save_product(name: str, unit_weight_g: float, price: int, qty: int) -> str:
    """新增或更新商品並加庫存。B 若提供 core.inventory.add_product 就優先使用。"""
    try:
        from core.inventory import add_product  # B 之後可能提供
    except ImportError:
        add_product = None
    if add_product is not None:
        add_product(name=name, unit_weight_g=float(unit_weight_g), unit_price=int(price),
                    quantity=int(qty), database_path=DB_PATH)
        return "via_core"

    conn = connect()
    try:
        row = conn.execute("SELECT id FROM products WHERE name = ?", (name,)).fetchone()
        if row:
            conn.execute(
                "UPDATE products SET unit_weight_g = ?, unit_price = ?, stock_quantity = stock_quantity + ? WHERE id = ?",
                (float(round(unit_weight_g, 2)), int(price), int(qty), row["id"]),
            )
            result = "updated"
        else:
            conn.execute(
                "INSERT INTO products (name, unit_weight_g, unit_price, stock_quantity) VALUES (?, ?, ?, ?)",
                (name, float(round(unit_weight_g, 2)), int(price), int(qty)),
            )
            result = "new"
        conn.commit()
        return result
    finally:
        conn.close()


def similar_products(weight_g: float, exclude_name: str, tolerance: float = 0.10) -> list[dict]:
    return _rows(
        "SELECT name, unit_weight_g FROM products WHERE name <> ? AND ABS(unit_weight_g - ?) <= ? * ?",
        (exclude_name, weight_g, weight_g, tolerance),
    )


# ---------- LINE 綁定 ----------

def find_user_by_line(line_user_id: str) -> dict | None:
    return _one(
        """SELECT u.id, u.name FROM c_line_users c JOIN users u ON u.id = c.user_id
           WHERE c.line_user_id = ?""",
        (line_user_id,),
    )


def unbind_line(line_user_id: str) -> str | None:
    """解除自己的 LINE 綁定，回傳原本綁定的名字；沒綁定就回傳 None。"""
    user = find_user_by_line(line_user_id)
    if not user:
        return None
    _execute("DELETE FROM c_line_users WHERE line_user_id = ?", (line_user_id,))
    return user["name"]


def bind_line(name: str, line_user_id: str) -> bool:
    conn = connect()
    try:
        user = conn.execute("SELECT id FROM users WHERE name = ?", (name,)).fetchone()
        if not user:
            return False
        conn.execute("DELETE FROM c_line_users WHERE line_user_id = ? OR user_id = ?", (line_user_id, user["id"]))
        conn.execute("INSERT INTO c_line_users (user_id, line_user_id) VALUES (?, ?)", (user["id"], line_user_id))
        conn.commit()
        return True
    finally:
        conn.close()


def loss_details(event_id: int) -> dict:
    rows = _rows("""SELECT p.name,li.quantity,li.unit_price FROM loss_items li
                    JOIN products p ON p.id=li.product_id WHERE li.event_id=?""", (event_id,))
    return {"items":"、".join(f"{r['name']}×{r['quantity']}" for r in rows),
            "amount":sum(r['quantity']*r['unit_price'] for r in rows)}


def return_items_text(return_id: int) -> str:
    rows=_rows("""SELECT p.name,SUM(ri.quantity) AS qty FROM return_items ri JOIN products p ON p.id=ri.product_id
                   WHERE ri.return_id=? GROUP BY p.id""",(return_id,))
    return "、".join(f"{r['name']}×{r['qty']}" for r in rows)
