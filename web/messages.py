"""LINE 訊息內容與 Bot 指令。純函式，可在終端機測試：
    python messages.py 帳單
"""
from datetime import datetime, timedelta, timezone

import db
from config import PUBLIC_BASE_URL

HELP = (
    "🍪 零食櫃小幫手指令\n"
    "・綁定 你的名字　（第一次使用先綁定）\n"
    "・解除綁定　取消自己的綁定\n"
    "・帳單　查自己本月欠多少\n"
    "・全部帳單　看大家本月欠款\n"
    "・排行　自首排行與熱門零食\n"
    "・零食清單　看所有零食\n"
    "・新增零食　把新零食放上秤登錄\n"
    "・補貨 名稱 包數　例：補貨 乖乖 5\n"
    "・待確認　看辨識不出來的紀錄\n"
    "・確認 編號 名稱 包數　例：確認 12 乖乖 1\n"
    "・確認歸還 編號 名稱 包數　處理歸還待確認\n"
    "・確認損失 編號 名稱 包數　處理未認領損失\n"
    "・異常歸還 編號　確認整筆未認領商品已放回\n"
    "・略過 編號　確認實體庫存已復原後不記帳\n"
    "・說明　顯示這段說明"
)

SESSION_MINUTES = 5
MIN_DELTA_G = 3.0


# ---------- 推播內容 ----------

from photo_access import signed_photo_url


def notification_messages(item: dict) -> list[dict]:
    """依通知種類產生訊息；回傳空 list 代表不推播（但仍標記為已處理）。"""
    src = item["source"]

    if src == "low_stock":
        return [_text(f"📦 {item['name']} 只剩 {item['stock_quantity']} 包，該補貨了！")]

    if src == "tx":
        if item.get("event_id"):
            return []  # 自首的結帳由事件通知負責
        return [_text(f"🍪 {item['user_name']} 拿了 {db.transaction_items_text(item['id'])}，記帳 {item['total_amount']} 元")]

    if src == "return":
        return [_text(f"📦 {item['user_name']} 歸還 {db.return_items_text(item['id'])}，帳款扣減 {item['total_refund']} 元")]

    # src == "event"
    weight = f"{abs(round(item['weight_diff_g'], 1))} g" if item.get("weight_diff_g") is not None else "不明"
    if item["event_type"] == "unauthorized_removal" and item["status"] == "unclaimed":
        msgs = [_text(f"🚨 抓到偷吃！\n時間：{item['tw_time']}\n重量少了：{weight}\n沒有人自首，已列入不明人士偷吃（#{item['id']}）")]
        loss = db.loss_details(item['id'])
        if item.get('reason') == 'loss_recorded':
            msgs[0]['text'] += f"\n已扣庫存：{loss['items']}（損失 {loss['amount']} 元），不記個人帳款。"
        elif (item.get('reason') or '').startswith('loss_'):
            msgs[0]['text'] += f"\n尚未扣庫存，請核對實物後輸入：確認損失 {item['id']} 名稱 包數"
        else:
            msgs[0]['text'] += "\n舊版事件，未自動扣庫存。"
        name = db.photo_name(item.get("photo_path"))
        if name and PUBLIC_BASE_URL.startswith("https://"):
            msgs.append({"type": "image", "url": signed_photo_url(name)})
        return msgs

    if item["event_type"] == "unauthorized_removal" and item["status"] == "resolved":
        if item.get('reason') == 'loss_returned':
            return [_text(f"📦 異常事件 #{item['id']} 商品已歸還，庫存恢復，無個人退款。")]
        if item.get('reason') == 'restored_before_timeout':
            return [_text(f"✅ 異常事件 #{item['id']} 已在警報期間放回，未扣庫存或帳款。")]
        tx = db.transaction_for_event(item["id"])
        if not tx:
            return []  # 被管理者略過
        return [_text(f"✋ {item['user_name']} 自首了！\n拿了 {tx['items']}，記帳 {tx['total_amount']} 元")]

    # 待確認（辨識不出來）
    if (item.get('reason') or '').startswith('return_'):
        return [_text(f"❓ 歸還待確認（#{item['id']}）\n{item['user_name']} 放回約 {weight}；尚未加庫存或扣減帳款。\n請核對商品及原始交易後輸入：確認歸還 {item['id']} 名稱 包數\n若不接受歸還，請先停止硬體監測，再移除放入物品及核對庫存；重啟後再略過。")]
    return [_text(
        f"❓ 需要確認（#{item['id']}）\n{item['user_name'] or '有人'} 拿走約 {weight}，系統判斷不出是哪個零食\n"
        f"請回覆：確認 {item['id']} 名稱 包數\n或：略過 {item['id']}"
    )]


def monthly_summary(month: str) -> str:
    lines = [f"🧾 {month} 零食帳單"]
    for b in db.balances(month):
        lines.append(f"・{b['name']}：{b['owed']} 元（{b['items']} 包）")
    un = db.unclaimed_thefts(month)
    if un["count"]:
        lines.append(f"・不明人士偷吃：{un['count']} 次（共 {un['weight_g']} g）")
    return "\n".join(lines)


def _text(t: str) -> dict:
    return {"type": "text", "text": t}


# ---------- 新增零食 ----------

def expire_stale_session() -> bool:
    s = db.get_session()
    if not s:
        return False
    started = datetime.fromisoformat(s["started_at"].replace("Z", "+00:00"))
    if datetime.now(timezone.utc) - started > timedelta(minutes=SESSION_MINUTES):
        db.end_session()
        return True
    return False


def _parse_name_numbers(text: str, numbers: int):
    """「乖乖 20 5」→ ('乖乖', [20, 5])。最後 numbers 個必須是正整數，名稱可以有空白。"""
    parts = text.split()
    if len(parts) < numbers + 1 or not all(p.isdigit() and int(p) > 0 for p in parts[-numbers:]):
        return None
    return " ".join(parts[:-numbers]), [int(p) for p in parts[-numbers:]]


def handle_register(text: str, line_user_id: str | None) -> str | None:
    expire_stale_session()
    session = db.get_session()

    if text == "新增零食":
        if not line_user_id:
            return "抓不到你的 LINE ID，請再試一次"
        if session and session["line_user_id"] != line_user_id:
            return "⏳ 有人正在登錄零食，請等他完成（或 5 分鐘後自動取消）"
        scale = db.get_scale()
        if not db.scale_online(scale):
            return "⚠️ 收不到秤的即時重量（秤的程式沒在執行，或 B 還沒接上 scale_state），暫時無法登錄"
        if not scale["stable"]:
            return "秤還在晃動，請先別碰零食櫃，幾秒後再傳一次「新增零食」"
        db.start_session(line_user_id, scale["weight_g"])
        return (
            "📦 進入登錄模式（暫停記帳）\n"
            f"目前秤重：{scale['weight_g']} g\n\n"
            "請把要登錄的零食放上秤，放好後傳「好了」\n"
            "・放越多包越準，例如放 5 包\n"
            "・隨時可以傳「取消」"
        )

    if not session or session["line_user_id"] != line_user_id:
        return None

    if text == "取消":
        db.end_session()
        return "已取消登錄，恢復正常記帳"

    if session["step"] == "wait_place":
        if text != "好了":
            return "放好零食後請傳「好了」，或傳「取消」"
        scale = db.get_scale()
        if not db.scale_online(scale) or not scale["stable"]:
            return "秤還在晃動或沒有回應，等幾秒再傳一次「好了」"
        delta = round(scale["weight_g"] - session["baseline_g"], 1)
        if delta < MIN_DELTA_G:
            return f"沒偵測到重量增加（變化 {delta} g），請確認零食有放上秤，再傳「好了」"
        db.update_session("wait_name", delta)
        return (
            f"⚖️ 偵測到增加 {delta} g\n\n"
            "請輸入：名稱 價格 包數\n"
            "例如：乖乖 20 5（放了 5 包、每包 20 元）\n"
            "只放 1 包可以省略包數：乖乖 20"
        )

    if session["step"] == "wait_name":
        parsed = _parse_name_numbers(text, 2) or _parse_name_numbers(text, 1)
        if not parsed:
            return "格式不對喔，請輸入：名稱 價格 包數\n例如：乖乖 20 5"
        name, nums = parsed
        price, qty = nums[0], (nums[1] if len(nums) > 1 else 1)
        unit = round(session["measured_g"] / qty, 2)
        result = db.save_product(name, unit, price, qty)
        db.end_session()
        lines = [
            f"✅ 已{'更新' if result == 'updated' else '登錄'}：{name}",
            f"單包 {unit} g｜{price} 元｜庫存 +{qty}",
            "已恢復正常記帳",
        ]
        close = db.similar_products(unit, name)
        if close:
            names = "、".join(f"{c['name']}（{c['unit_weight_g']} g）" for c in close)
            lines.append(f"\n⚠️ 跟 {names} 重量很接近，拿取時可能會判斷錯")
        return "\n".join(lines)

    return None


# ---------- 補貨與待確認（呼叫 B 的 core 函式） ----------

def handle_restock(text: str) -> str:
    from core.inventory import confirm_restock, create_restock_event

    parsed = _parse_name_numbers(text[2:].strip(), 1)
    if not parsed:
        return "請輸入：補貨 名稱 包數\n例如：補貨 乖乖 5"
    name, (qty,) = parsed
    product = db.find_product(name)
    if not product:
        return f"找不到「{name}」，傳「零食清單」看有哪些"
    event_id = create_restock_event(database_path=db.DB_PATH)
    confirm_restock(event_id, {product["id"]: qty}, database_path=db.DB_PATH)
    return f"📦 已補貨：{name} +{qty} 包（目前 {product['stock_quantity'] + qty} 包）"


def handle_review_list() -> str:
    items = db.review_events()
    if not items:
        return "👍 沒有需要確認的紀錄"
    lines = ["❓ 待確認的紀錄"]
    for e in items:
        w = f"{round(e['weight_diff_g'], 1)} g" if e["weight_diff_g"] is not None else "不明重量"
        reason = e.get('reason') or ''
        kind = '歸還' if reason.startswith('return_') else ('庫存損失' if reason.startswith('loss_') else '拿取')
        lines.append(f"・#{e['id']}　{e['tw_time'][5:]}　{e['user_name']}　{kind}　{w}")
    lines.append("\n拿取：確認 編號 名稱 包數\n歸還：確認歸還 編號 名稱 包數\n庫存損失：確認損失 編號 名稱 包數\n略過前須核對實際庫存。")
    return "\n".join(lines)


def handle_confirm(text: str) -> str:
    from core.transaction import record_purchase

    parts = text.split()
    # 確認 12 乖乖 1 [巧克力 2 ...]
    if len(parts) < 4 or not parts[1].isdigit() or len(parts[2:]) % 2:
        return "請輸入：確認 編號 名稱 包數\n例如：確認 12 乖乖 1\n多種零食：確認 12 乖乖 1 巧克力 1"
    event_id = int(parts[1])
    event = next((e for e in db.review_events() if e["id"] == event_id), None)
    if not event:
        return f"#{event_id} 不是待確認的紀錄，傳「待確認」看清單"
    reason = event.get('reason') or ''
    if reason.startswith('return_') or reason.startswith('loss_'):
        return "此事件不是購買，請使用「確認歸還」或「確認損失」。"
    quantities = {}
    for name, qty in zip(parts[2::2], parts[3::2]):
        product = db.find_product(name)
        if not product or not qty.isdigit() or int(qty) <= 0:
            return f"「{name} {qty}」看不懂，名稱要跟零食清單一樣，包數要是正整數"
        quantities[product["id"]] = quantities.get(product["id"], 0) + int(qty)
    try:
        _, amount = record_purchase(f"review:{event_id}", event["user_id"], quantities,
                                    event_id=event_id, database_path=db.DB_PATH)
    except ValueError as err:
        return f"記帳失敗：{err}"
    return f"✅ 已確認 #{event_id}：{event['user_name']} 記帳 {amount} 元"


def handle_adjustment(text: str) -> str:
    from core.returns import record_return, confirm_loss, return_loss
    import sqlite3
    parts=text.split()
    cmd=parts[0]
    if len(parts)<2 or not parts[1].isdigit():
        return f"請輸入：{cmd} 編號" + (" 名稱 包數" if cmd!='異常歸還' else "")
    eid=int(parts[1])
    try:
        if cmd=='異常歸還':
            if len(parts)!=2:
                return "請輸入：異常歸還 編號（先確認整筆商品已實際放回）"
            names=return_loss(eid,database_path=db.DB_PATH)
            return f"✅ #{eid} 已恢復庫存：{'、'.join(names)}，不退個人帳款。"
        if len(parts)<4 or len(parts[2:])%2:
            return f"請輸入：{cmd} 編號 名稱 包數（多種商品以名稱、數量成對輸入）"
        quantities={}
        for name,qty in zip(parts[2::2],parts[3::2]):
            product=db.find_product(name)
            if not product or not qty.isdigit() or int(qty)<=0:
                return f"商品或數量錯誤：{name} {qty}"
            quantities[product['id']]=quantities.get(product['id'],0)+int(qty)
        if cmd=='確認損失':
            names=confirm_loss(eid,quantities,database_path=db.DB_PATH)
            return f"✅ #{eid} 已扣庫存：{'、'.join(names)}，不記個人帳款。"
        event=db.get_event(eid)
        if not event or not event['user_id']:
            return "不是使用者歸還事件"
        if event.get("reason") == "return_confirmed":
            return f"#{eid} 已處理，未重複扣減帳款。"
        _,amount,names=record_return(f"return-review:{eid}",event['user_id'],quantities,event_id=eid,database_path=db.DB_PATH)
        return f"✅ #{eid} 已確認歸還：{'、'.join(names)}，帳款扣減 {amount} 元。"
    except (ValueError,sqlite3.Error) as err:
        return f"無法處理：{err}"


def handle_dismiss(text: str) -> str:
    parts = text.split()
    if len(parts) != 2 or not parts[1].isdigit():
        return "請輸入：略過 編號"
    if db.dismiss_event(int(parts[1])):
        return f"已略過 #{parts[1]}，不記帳"
    return f"#{parts[1]} 不是待確認的紀錄"


# ---------- Bot 指令入口 ----------

def handle_command(text: str, line_user_id: str | None) -> str | None:
    text = text.strip()
    month = db.current_month()

    answer = handle_register(text, line_user_id)
    if answer is not None:
        return answer

    if text in ("說明", "help", "指令"):
        return HELP

    if text == "解除綁定":
        name = db.unbind_line(line_user_id) if line_user_id else None
        return f"已解除綁定：{name}" if name else "你目前沒有綁定任何人"

    if text.startswith("綁定"):
        name = text[2:].strip()
        if not name:
            return "請輸入：綁定 你的名字"
        if not line_user_id:
            return "抓不到你的 LINE ID，請再試一次"
        if db.bind_line(name, line_user_id):
            return f"✅ 已綁定：{name}"
        names = "、".join(u["name"] for u in db.users()) or "（還沒有使用者）"
        return f"找不到「{name}」。目前的使用者有：{names}"

    if text in ("帳單", "我欠多少"):
        user = db.find_user_by_line(line_user_id) if line_user_id else None
        if not user:
            return "你還沒綁定喔，請先輸入：綁定 你的名字"
        items = db.user_bill(user["id"], month)
        lines = [f"🧾 {user['name']} 的 {month} 帳單"]
        lines += [f"・{i['product']} ×{i['qty']}：{i['amount']} 元" for i in items] or ["・本月還沒拿零食"]
        lines.append(f"合計：{sum(i['amount'] for i in items)} 元")
        return "\n".join(lines)

    if text == "全部帳單":
        return monthly_summary(month)

    if text == "排行":
        lines = [f"🏆 {month} 自首排行"]
        ranked = sorted((b for b in db.balances(month) if b["thefts"]), key=lambda b: b["thefts"], reverse=True)
        lines += [f"・{b['name']}：{b['thefts']} 次" for b in ranked] or ["・本月大家都很乖"]
        un = db.unclaimed_thefts(month)
        if un["count"]:
            lines.append(f"・不明人士偷吃：{un['count']} 次")
        lines.append("\n🔥 熱門零食")
        lines += [f"・{p['name']}：{p['qty']} 包" for p in db.popular_products(month)[:3]] or ["・還沒有紀錄"]
        return "\n".join(lines)

    if text == "零食清單":
        items = db.products()
        if not items:
            return "還沒有任何零食，傳「新增零食」開始登錄"
        return "📋 零食清單\n" + "\n".join(
            f"・{p['name']}：{p['unit_weight_g']} g／{p['unit_price']} 元／庫存 {p['stock_quantity']}" for p in items
        )

    if text.startswith("補貨"):
        return handle_restock(text)
    if text == "待確認":
        return handle_review_list()
    if text.split() and text.split()[0] in ("確認歸還", "確認損失", "異常歸還"):
        return handle_adjustment(text)
    if text.startswith("確認"):
        return handle_confirm(text)
    if text.startswith("略過"):
        return handle_dismiss(text)

    return None


if __name__ == "__main__":
    import sys

    db.init_db()
    print(handle_command(" ".join(sys.argv[1:]) or "說明", "U_terminal_test") or "(不是指令)")
