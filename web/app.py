"""Flask 網頁：儀表板、照片、LINE webhook。

    python app.py   → http://localhost:5000
"""
from flask import Flask, abort, jsonify, render_template, request, send_from_directory

import os
import db
from config import LINE_TARGET_ID
from photo_access import valid_photo_token
import line_client
from config import LINE_CHANNEL_SECRET, LOW_STOCK, PHOTO_DIR, PORT
from messages import handle_command

app = Flask(__name__)
db.init_db()


@app.before_request
def restrict_public_access():
    if os.getenv("PUBLIC_ONLY", "0") != "1":
        return

    if request.endpoint not in ("callback", "photo"):
        abort(404)

    if request.endpoint == "photo":
        filename = request.view_args["filename"]
        token = request.args.get("token", "")
        if not valid_photo_token(filename, token):
            abort(403)



@app.get("/")
def index():
    return render_template("index.html")


@app.get("/api/dashboard")
def dashboard():
    month = db.current_month()
    scale = db.get_scale()
    return jsonify(
        month=month,
        balances=db.balances(month),
        unclaimed=db.unclaimed_thefts(month),
        review=db.review_events(),
        recent=db.recent_activity(15),
        products=db.products(),
        popular=db.popular_products(month),
        low_stock=LOW_STOCK,
        scale=dict(scale, online=db.scale_online(scale)),
    )


@app.get("/photos/<path:filename>")
def photo(filename):
    return send_from_directory(PHOTO_DIR, filename)


_handler = None
if LINE_CHANNEL_SECRET:
    try:
        from linebot.v3 import WebhookHandler
        from linebot.v3.webhooks import JoinEvent, MessageEvent, TextMessageContent

        _handler = WebhookHandler(LINE_CHANNEL_SECRET)

        @_handler.add(MessageEvent, message=TextMessageContent)
        def on_text(event):
            if not LINE_TARGET_ID:
                return
            if getattr(event.source, "group_id", None) != LINE_TARGET_ID:
                return
            answer = handle_command(event.message.text, getattr(event.source, "user_id", None))
            if answer:
                line_client.reply(event.reply_token, [{"type": "text", "text": answer}])

        @_handler.add(JoinEvent)
        def on_join(event):
            group_id = getattr(event.source, "group_id", None)
            print(f"[LINE] Bot 被加入群組，groupId = {group_id}")
            line_client.reply(event.reply_token, [{"type": "text", "text":
                f"大家好，我是零食櫃小幫手！\n請把這個 ID 填進 .env 的 LINE_TARGET_ID：\n{group_id}\n\n輸入「說明」看指令"}])
    except ImportError:
        print("⚠ 有設定 LINE_CHANNEL_SECRET，但沒裝 line-bot-sdk：pip install line-bot-sdk")


@app.post("/callback")
def callback():
    if _handler is None:
        abort(503, "LINE webhook 尚未設定")
    from linebot.v3.exceptions import InvalidSignatureError

    try:
        _handler.handle(request.get_data(as_text=True), request.headers.get("X-Line-Signature", ""))
    except InvalidSignatureError:
        abort(400)
    return "OK"


if __name__ == "__main__":
    print(f"資料庫：{db.DB_PATH}")
    app.run(host="0.0.0.0", port=PORT, debug=False)
