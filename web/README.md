# web/：網頁儀表板與 LINE Bot（C 負責）

直接讀寫 B 的資料庫 `database/snack.db`，並呼叫 B 的 `core` 函式（補貨、確認記帳）。
C 自己的資料都放在 `c_` 開頭的表，不修改 B 的表結構。

## 檔案

| 檔案 | 用途 |
|---|---|
| `app.py` | Flask 網頁、照片網址、LINE webhook |
| `notifier.py` | 每 2 秒檢查新狀況並推播 LINE |
| `messages.py` | Bot 指令與所有訊息內容 |
| `db.py` | 資料庫查詢（UTC 自動轉台灣時間） |
| `line_client.py` | LINE 推播／回覆；沒金鑰時只印在終端機 |
| `monthly_bill.py` | 月結帳單 |
| `simulate.py` | 模擬器：用 B 的狀態機產生拿取、偷吃、自首、待確認；也有假秤 |
| `c_schema.sql` | C 自己的表（共用的 `scale_state` 由核心資料庫初始化） |
| `templates/index.html` | 儀表板頁面 |

## 安裝（Windows，在 `web` 資料夾裡）

```
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
```

正式展示使用新資料庫時，直接啟動服務即可從空白商品清單開始。

## 執行

| 終端機 | 指令 |
|---|---|
| 1 網頁 | `python app.py` → http://localhost:5000 |
| 2 通道 | `& "C:\Program Files (x86)\cloudflared\cloudflared.exe" tunnel --protocol http2 --url http://localhost:5000` |
| 3 通知 | `python notifier.py` |
| 4 模擬 | `python simulate.py buy "零食名稱" 王宇崴` 等（見下方） |

每次開通道網址都會變：更新 `.env` 的 `PUBLIC_BASE_URL` → 重啟 `app.py` → LINE Developers 的 Webhook URL 改成 `新網址/callback` → Verify。

## 模擬器

`python simulate.py reset` 會**清空並重建** `DB_PATH` 指向的測試資料庫（預設 `database/snack.db`）。重建後會加入模擬使用者並初始化假秤，商品、庫存和交易從 0 開始。

先用 LINE「新增零食」登錄品項，再把指令中的「零食名稱」換成已登錄的名稱。隨機模擬 `live` 會選用有庫存的品項。

```
python simulate.py buy "零食名稱" 王宇崴    # 刷卡拿一包
python simulate.py theft "零食名稱"        # 偷吃（10 秒沒人自首）
python simulate.py confess "零食名稱" 陳帝通  # 偷拿後按按鈕自首
python simulate.py review 王宇崴          # 辨識不出來 → 待確認
python simulate.py live                   # 隨機情境（LINE 推播模式下別用，會耗則數）
python simulate.py scale                  # 假秤，用來測「新增零食」
```

## Bot 指令

| 指令 | 功能 |
|---|---|
| `綁定 王宇崴` | 綁定自己的 LINE 帳號 |
| `帳單` / `全部帳單` | 自己／大家本月欠款 |
| `排行` | 自首排行、不明偷吃、熱門零食 |
| `零食清單` | 品項、重量、價格、庫存 |
| `新增零食` → `好了` → `可樂果 25 5` | 把新零食放上秤登錄 |
| `補貨 乖乖 5` | 呼叫 B 的 `confirm_restock` |
| `待確認` | 列出辨識不出來的紀錄 |
| `確認 12 乖乖 1` | 呼叫 B 的 `record_purchase` 補記帳 |
| `略過 12` | 不記帳，結案 |

## 推播規則

| 狀況（讀 B 的 events） | 推播 |
|---|---|
| `unauthorized_removal` → `unclaimed` | 🚨 抓到偷吃 + 照片 |
| `unauthorized_removal` → `resolved` 且有交易 | ✋ XX 自首了 |
| `pending_review` 是 `pending`，或 `unauthorized_removal` 是 `pending` 且有 `user_id` | ❓ 需要確認 |
| 商品 `stock_quantity` ≤ `LOW_STOCK` | 📦 該補貨了（補貨後才會再提醒） |
| 一般交易 | 預設不推播（`NOTIFY_TAKE=true` 才發） |

## B、C、A 整合介面

1. **`scale_state`**：B 的 `observe_weight()` 更新 `weight_g`、`stable`、`updated_at`（UTC）。秤不穩時會保留最後一筆穩定重量，並寫入 `stable = 0`。硬體需要持續回報，超過 30 秒沒更新時，C 會視為秤離線。
2. **登錄模式**：`scale_state.mode = 'register'` 時，狀態機繼續回報重量並暫停新的取用及異常判斷。恢復正常模式後，以第一筆穩定重量作為新的基準。
3. **辨識讀資料庫**：`core/recognition.py` 從 `products` 表讀取資料，零食登錄完成後即可參與辨識。
4. **`add_product()`**（選配）：B 若在 `core.inventory` 提供 `add_product(name, unit_weight_g, unit_price, quantity, database_path)`，C 會自動改用它；沒有就直接 INSERT `products`。
5. **照片**：A 拍照後把**檔名**寫進 `events.photo_path`，照片放在 `PHOTO_DIR`（預設 repo 根目錄的 `photos/`）。
6. **略過**：`略過` 會把事件改成 `status='resolved'、reason='dismissed_by_admin'`，這是 C 唯一會寫 B 事件表的地方。
