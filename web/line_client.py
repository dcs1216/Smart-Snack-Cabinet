"""LINE Messaging API 包裝。DRY_RUN 時只印出訊息，不需要裝 line-bot-sdk。

訊息格式（內部用）：
    {"type": "text", "text": "..."}
    {"type": "image", "url": "https://.../photos/xxx.jpg"}
"""
from config import DRY_RUN, LINE_CHANNEL_ACCESS_TOKEN, LINE_TARGET_ID


def _to_sdk(messages):
    from linebot.v3.messaging import ImageMessage, TextMessage

    out = []
    for m in messages:
        if m["type"] == "text":
            out.append(TextMessage(text=m["text"]))
        elif m["type"] == "image":
            # LINE 規定圖片要是 HTTPS 網址（JPEG/PNG）
            out.append(ImageMessage(original_content_url=m["url"], preview_image_url=m["url"]))
    return out[:5]  # 一次最多 5 則


def _print(kind: str, target: str, messages) -> None:
    print(f"\n[乾跑 {kind} → {target or '(未設定 LINE_TARGET_ID)'}]")
    for m in messages:
        print("  " + (m["text"].replace("\n", "\n  ") if m["type"] == "text" else f"🖼 {m['url']}"))


def push(messages, to: str | None = None) -> None:
    """主動推播（會用掉免費則數）。"""
    to = to or LINE_TARGET_ID
    if DRY_RUN:
        _print("推播", to, messages)
        return
    from linebot.v3.messaging import ApiClient, Configuration, MessagingApi, PushMessageRequest

    with ApiClient(Configuration(access_token=LINE_CHANNEL_ACCESS_TOKEN)) as client:
        MessagingApi(client).push_message(PushMessageRequest(to=to, messages=_to_sdk(messages)))


def reply(reply_token: str, messages) -> None:
    """回覆使用者訊息（不算免費則數）。"""
    if not LINE_CHANNEL_ACCESS_TOKEN:
        _print("回覆", "reply_token", messages)
        return
    from linebot.v3.messaging import ApiClient, Configuration, MessagingApi, ReplyMessageRequest

    with ApiClient(Configuration(access_token=LINE_CHANNEL_ACCESS_TOKEN)) as client:
        MessagingApi(client).reply_message(
            ReplyMessageRequest(reply_token=reply_token, messages=_to_sdk(messages))
        )
