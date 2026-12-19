from RPLCD.i2c import CharLCD
import time

LCD_ADDRESS = 0x27
LCD_PORT = 1
LCD_COLS = 16
LCD_ROWS = 2


class LCDDisplay:

    def __init__(self):
        self.lcd = CharLCD(
            i2c_expander="PCF8574",
            address=LCD_ADDRESS,
            port=LCD_PORT,
            cols=LCD_COLS,
            rows=LCD_ROWS,
            auto_linebreaks=False,
            backlight_enabled=True
        )

        self.previous_display = None
        self.clear()

    # ====================
    # 文字格式處理
    # ====================

    def format_line(self, text):
        text = str(text)
        text = "".join(
            c if 32 <= ord(c) <= 126 else "?"
            for c in text
        )

        return text[:LCD_COLS].ljust(LCD_COLS)

    # ====================
    # 顯示兩行文字
    # ====================

    def display(self, line1="", line2=""):
        line1 = self.format_line(line1)
        line2 = self.format_line(line2)

        current_display = (line1, line2)

        # 避免重複更新相同畫面
        if current_display == self.previous_display:
            return

        self.lcd.cursor_pos = (0, 0)
        self.lcd.write_string(line1)

        self.lcd.cursor_pos = (1, 0)
        self.lcd.write_string(line2)

        self.previous_display = current_display

    # ====================
    # 清空畫面
    # ====================

    def clear(self):
        self.lcd.clear()
        self.previous_display = None

    # ====================
    # 控制背光
    # ====================

    def set_backlight(self, enabled):
        self.lcd.backlight_enabled = bool(enabled)

    # ====================
    # 結束通訊
    # ====================

    def close(self):
        self.lcd.close(clear=True)


# ====================
# 獨立執行測試
# ====================

if __name__ == "__main__":

    lcd = LCDDisplay()

    try:
        print("測試 1：待機畫面")
        lcd.display("Snack Cabinet", "System Ready")
        time.sleep(3)

        print("測試 2：使用者辨識")
        lcd.display("Hello Simon", "Take your snack")
        time.sleep(3)

        print("測試 3：商品取用")
        lcd.display("Hi-Chew x2", "Total: $40")
        time.sleep(3)

        print("測試 4：補貨")
        lcd.display("Restock OK", "Items added: 2")
        time.sleep(3)

        print("測試 5：異常取用")
        lcd.display("WARNING!", "Unauthorized")
        time.sleep(3)

        print("測試 6：背光控制")
        lcd.set_backlight(False)
        time.sleep(2)
        lcd.set_backlight(True)

        lcd.display("All Tests Done", "LCD Ready")

        print("測試完成，按 Ctrl+C 結束")

        while True:
            time.sleep(0.5)

    except KeyboardInterrupt:
        print("\nLCD 測試停止")

    finally:
        lcd.close()
