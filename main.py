from core.database import initialize_database


def main() -> None:
    try:
        from hardware.pi_runtime import run
    except ModuleNotFoundError as error:
        if error.name not in ("hardware", "hardware.pi_runtime"):
            raise
        raise SystemExit(
            "請加入 hardware/pi_runtime.py，並提供 Pi 正式入口 run()。"
        ) from None

    initialize_database()
    run()


if __name__ == "__main__":
    main()
