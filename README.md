# 誰偷吃？智慧共享零食櫃

物聯網實務應用期末專題，以 Raspberry Pi 整合秤重、使用者識別、記帳、異常拍照及 LINE 通知。

## 系統架構

感測器與按鈕 → Raspberry Pi 硬體程式 → 核心狀態機與 SQLite
→ Flask 儀表板、LINE Bot 與通知程式。

- hardware/：秤重、LCD、RFID、按鈕、蜂鳴器、相機及硬體整合。
- core/：商品辨識、取用判斷、交易、歸還與庫存處理。
- database/：SQLite 資料表結構。
- web/：網頁儀表板、LINE 指令與推播。
- start.sh：統一啟動服務。

## 主要功能

- 根據穩定重量差辨識商品，最多辨識三包商品組合。
- 授權取用後記帳並扣除庫存。
- 未授權取用觸發警報、拍照及自首流程。
- 未認領且可辨識的損失扣除庫存，不直接計入個人帳單。
- 支援購買歸還與指定異常事件的歸還處理。
- 無法唯一辨識時保留紀錄，交由人工確認。
- LINE 提供綁定、帳單、商品登錄、補貨及事件處理。
- 網頁顯示帳務、庫存、事件及秤重狀態。

本專題的「記帳」是累計欠款，沒有串接金流付款。

## 展示硬體

- Raspberry Pi
- HX711 與荷重元
- I2C LCD1602
- 三個使用者按鈕
- 蜂鳴器
- Pi Camera
- RC522 RFID 模組（選配）

展示以按鈕提供使用者識別；RC522 因接觸穩定性問題列為選配。

## 展示環境啟動

以下使用已完成套件安裝、接線及校正的樹莓派環境。

先設定 web/.env，內容參考 web/.env.example。
硬體、網頁與通知程式必須使用相同的資料庫與照片目錄。
LINE webhook 與照片傳送需要可公開存取的 HTTPS 網址；
本展示透過 ngrok 轉送至 webhook 服務。

第一個終端機：

```bash
cd ~/workspace/Smart-Snack-Cabinet
source ~/workspace/venv/bin/activate
DEMO_SCAN=1 RFID_ENABLED=0 BUZZER_ENABLED=1 ./start.sh live
```

第二個終端機：

```bash
cd ~/workspace/Smart-Snack-Cabinet
source ~/workspace/venv/bin/activate
python hardware/button_bridge.py
```

按鈕對應：
- GPIO23：User 1
- GPIO24：User 2
- GPIO27：User 3

使用者與卡號對應須先登錄於資料庫。
本機儀表板：http://127.0.0.1:5000

停止時，分別在兩個終端機按 Ctrl+C。

## 秤重單獨測試

先停止整合程式，避免同時操作感測器：

```bash
python -m hardware.weight_v2
```

需要重新歸零時，先清空秤台再執行：

```bash
python -m hardware.weight_v2 --tare
```

hardware/calibration.json 是展示裝置的校正資料，
更換荷重元、接線或秤台後須重新確認校正。

## 限制與注意事項

- 單一秤台無法保證分辨重量相近的不同商品組合。
- 商品重量應使用包含包裝的實測重量。
- 秤台晃動、碰觸與接線鬆動可能影響辨識。
- 歸還不會直接刪除原始購買紀錄，而是另外保存歸還紀錄。
- 正式資料庫、照片、執行紀錄及金鑰不納入版本控制。
- 新環境須另外安裝硬體相依套件及設定 GPIO、I2C、SPI、相機。
