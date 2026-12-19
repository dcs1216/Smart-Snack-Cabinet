from pathlib import Path
from contextlib import closing

from core.database import connect_database
from .camera import Camera


class PhotoRecorder:

    def __init__(self, database_path, photo_dir):

        self.database_path = database_path
        self.photo_dir = Path(photo_dir).resolve()

        self.camera = Camera(
            photo_dir=self.photo_dir
        )

        self.pending = {}

    def capture_event(self, event_id):

        if event_id is None:
            return

        if event_id in self.pending:
            return

        try:
            future = self.camera.capture_async()

            self.pending[event_id] = future

            print(
                f"[Camera] 開始拍攝事件 #{event_id}",
                flush=True
            )

        except Exception as error:
            print(f"[Camera] 啟動失敗：{error}")

    def poll(self):

        for event_id, future in list(
            self.pending.items()
        ):

            if not future.done():
                continue

            del self.pending[event_id]

            try:
                filename = Path(future.result()).name

                path = self.photo_dir / filename

                if not path.is_file():
                    raise FileNotFoundError(path)

                if path.stat().st_size == 0:
                    raise RuntimeError("照片是空檔案")

                with closing(
                    connect_database(
                        self.database_path
                    )
                ) as conn:

                    with conn:
                        result = conn.execute(
                            """
                            UPDATE events
                            SET photo_path = ?
                            WHERE id = ?
                            AND event_type =
                                'unauthorized_removal'
                            AND photo_path IS NULL
                            """,
                            (filename, event_id)
                        )

                        if result.rowcount != 1:
                            raise RuntimeError(
                                "無法關聯異常事件"
                            )

                print(
                    f"[Camera] 事件 #{event_id}"
                    f" 照片已寫入：{filename}",
                    flush=True
                )

            except Exception as error:

                print(
                    f"[Camera] 事件 #{event_id}"
                    f" 處理失敗：{error}",
                    flush=True
                )

    def close(self):

        try:
            self.camera.close()
        finally:
            self.poll()
