#!/usr/bin/env bash
set -euo pipefail
umask 077

ROOT="$(cd "$(dirname "$0")" && pwd)"
source "$HOME/workspace/venv/bin/activate"

MODE="${1:-local}"

unset LINE_CHANNEL_ACCESS_TOKEN
unset LINE_CHANNEL_SECRET
unset LINE_TARGET_ID
unset PUBLIC_BASE_URL
unset PHOTO_SIGNING_KEY

case "$MODE" in
    local)
        export DB_PATH="$ROOT/simulation/unified-local/snack.db"
        export PHOTO_DIR="$ROOT/simulation/unified-local/photos"
        export LINE_CHANNEL_ACCESS_TOKEN=""
        export LINE_CHANNEL_SECRET=""
        export LINE_TARGET_ID=""
        export PUBLIC_BASE_URL=""
        ;;
    live)
        export DB_PATH="$ROOT/database/snack.db"
        export PHOTO_DIR="$ROOT/photos"
        command -v ngrok >/dev/null
        ;;
    *)
        echo "用法：./start.sh local 或 live"
        exit 1
        ;;
esac

export RFID_ENABLED="${RFID_ENABLED:-0}"
export BUZZER_ENABLED="${BUZZER_ENABLED:-0}"

if ss -H -ltn | awk '{print $4}' | grep -E ':(5000|5001)$' >/dev/null ||
   pgrep -x ngrok >/dev/null; then
    echo "請先停止舊的 Flask 與 ngrok 程序"
    exit 1
fi

LOG_DIR="$ROOT/logs/$(date +%Y%m%d-%H%M%S)"

mkdir -p "$(dirname "$DB_PATH")" "$PHOTO_DIR" "$LOG_DIR"

PIDS=()

cleanup() {
    echo "正在停止所有服務..."
    for pid in "${PIDS[@]}"; do
        kill -TERM "$pid" 2>/dev/null || true
    done
    wait || true
    echo "服務已停止"
}

trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

start() {
    local name="$1"
    local dir="$2"
    shift 2
    (cd "$dir" && exec "$@") > "$LOG_DIR/$name.log" 2>&1 &
    PIDS+=("$!")
    echo "$name 已啟動，PID=$!"
}

cd "$ROOT/web"

python - <<'PY'
import os
import config
import db

if os.environ["PUBLIC_BASE_URL"] if "PUBLIC_BASE_URL" in os.environ else config.PUBLIC_BASE_URL:
    assert not config.DRY_RUN, "LINE 設定不完整"
    assert config.LINE_CHANNEL_SECRET
    assert os.getenv("PHOTO_SIGNING_KEY")

db.init_db()
print("資料庫初始化完成")
PY

start dashboard "$ROOT/web" \
    env PUBLIC_ONLY=0 python -u -m flask \
    --app app run --host 127.0.0.1 --port 5000

start webhook "$ROOT/web" \
    env PUBLIC_ONLY=1 python -u -m flask \
    --app app run --host 127.0.0.1 --port 5001

start hardware "$ROOT" python -u -c '
import os
import signal
from pathlib import Path
from hardware.pi_runtime import run

signal.signal(signal.SIGTERM, signal.default_int_handler)

try:
    run(
        database_path=Path(os.environ["DB_PATH"]),
        photo_dir=Path(os.environ["PHOTO_DIR"])
    )
except KeyboardInterrupt:
    pass
'

if [ "$MODE" = "live" ]; then
    start ngrok "$ROOT" ngrok http 5001

    python - <<'PY'
import time
import json
from urllib.request import urlopen
from config import PUBLIC_BASE_URL

assert PUBLIC_BASE_URL.startswith("https://")

for _ in range(30):
    try:
        with urlopen(
            "http://127.0.0.1:4040/api/tunnels",
            timeout=2
        ) as response:
            tunnels = json.load(response)["tunnels"]

        if any(t["public_url"] == PUBLIC_BASE_URL for t in tunnels):
            print("ngrok 固定網址確認成功")
            break
    except Exception:
        pass
    time.sleep(1)
else:
    raise RuntimeError("ngrok 尚未建立正確通道")
PY
fi

start notifier "$ROOT/web" python -u notifier.py

echo
echo "================================"
echo "智慧零食櫃系統已啟動"
echo "模式：$MODE"
echo "RFID：$RFID_ENABLED"
echo "蜂鳴器：$BUZZER_ENABLED"
echo "資料庫：$DB_PATH"
echo "紀錄：$LOG_DIR"
echo "網頁：http://127.0.0.1:5000"
echo "按 Ctrl+C 停止所有服務"
echo "================================"

wait -n
