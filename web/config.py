"""C（web）的設定。預設直接使用 B 的資料庫 database/snack.db。"""
import os
import sys
from datetime import timedelta, timezone
from pathlib import Path

WEB_DIR = Path(__file__).resolve().parent
REPO_ROOT = WEB_DIR.parent

# 讓 web/ 裡的程式可以 import B 的 core 模組
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

try:
    from dotenv import load_dotenv

    load_dotenv(WEB_DIR / ".env")
except ImportError:
    pass


def _path(name: str, default: Path) -> Path:
    value = os.getenv(name, "").strip()
    if not value:
        return default
    p = Path(value)
    return p if p.is_absolute() else REPO_ROOT / p


def _bool(name: str, default: bool = False) -> bool:
    return os.getenv(name, str(default)).strip().lower() in ("1", "true", "yes", "on")


DB_PATH = _path("DB_PATH", REPO_ROOT / "database" / "snack.db")
PHOTO_DIR = _path("PHOTO_DIR", REPO_ROOT / "photos")

LINE_CHANNEL_ACCESS_TOKEN = os.getenv("LINE_CHANNEL_ACCESS_TOKEN", "").strip()
LINE_CHANNEL_SECRET = os.getenv("LINE_CHANNEL_SECRET", "").strip()
LINE_TARGET_ID = os.getenv("LINE_TARGET_ID", "").strip()
PUBLIC_BASE_URL = os.getenv("PUBLIC_BASE_URL", "").strip().rstrip("/")

NOTIFY_TAKE = _bool("NOTIFY_TAKE", False)
POLL_INTERVAL = float(os.getenv("POLL_INTERVAL", "2"))
LOW_STOCK = int(os.getenv("LOW_STOCK", "2"))
PORT = int(os.getenv("PORT", "5000"))
SCALE_STALE_SECONDS = int(os.getenv("SCALE_STALE_SECONDS", "30"))  # 秤超過幾秒沒更新就視為離線

TW = timezone(timedelta(hours=8))
DRY_RUN = not LINE_CHANNEL_ACCESS_TOKEN or not LINE_TARGET_ID
