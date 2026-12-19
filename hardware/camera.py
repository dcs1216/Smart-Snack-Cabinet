from pathlib import Path
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4
import subprocess
import time


PHOTO_DIR = Path(__file__).resolve().parent / "photos"


class Camera:

    def __init__(self, photo_dir=PHOTO_DIR):
        self.photo_dir = Path(photo_dir).resolve()
        self.photo_dir.mkdir(parents=True, exist_ok=True)

        self.executor = ThreadPoolExecutor(max_workers=1)

    # ====================
    # 拍照
    # ====================

    def capture(self):

        timestamp = datetime.now().strftime(
            "%Y%m%d_%H%M%S_%f"
        )

        filename = f"alert_{timestamp}_{uuid4().hex[:8]}.jpg"
        path = self.photo_dir / filename
        temp_path = self.photo_dir / f".{filename}"

        command = [
            "rpicam-still", "--rotation", "180",
            "-n",
            "-t", "1000",
            "--width", "1280",
            "--height", "720",
            "-o", str(temp_path)
        ]

        try:
            subprocess.run(
                command,
                capture_output=True,
                text=True,
                timeout=15,
                check=True
            )

            if not temp_path.exists():
                raise RuntimeError("照片未成功建立")

            if temp_path.stat().st_size == 0:
                raise RuntimeError("照片檔案為空")

            temp_path.replace(path)

            print(f"拍照成功：{filename}")

            return filename

        except Exception as e:
            print(f"拍照失敗：{e}")
            raise

        finally:
            temp_path.unlink(missing_ok=True)

    # ====================
    # 非阻塞式拍照
    # ====================

    def capture_async(self):
        return self.executor.submit(self.capture)

    # ====================
    # 結束相機模組
    # ====================

    def close(self):
        self.executor.shutdown(
            wait=True,
            cancel_futures=True
        )


# ====================
# 獨立測試
# ====================

if __name__ == "__main__":

    camera = Camera()

    try:
        input("按 Enter 開始拍照：")

        start = time.monotonic()
        future = camera.capture_async()

        while not future.done():
            elapsed = time.monotonic() - start

            print(
                f"主程式持續運作：{elapsed:.1f}s"
            )

            time.sleep(0.5)

        filename = future.result()

        print(f"照片檔名：{filename}")
        print(f"照片位置：{camera.photo_dir / filename}")
        print(f"拍照耗時：{time.monotonic() - start:.2f}s")

    except KeyboardInterrupt:
        print("\n相機測試停止")

    finally:
        camera.close()
