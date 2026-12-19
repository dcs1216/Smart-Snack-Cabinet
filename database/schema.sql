-- 使用者資料表。rfid_uid 是卡片識別碼，button_id 是對應的按鈕 ID。
-- 可先登記姓名，再綁定卡片或按鈕。
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL CHECK (length(trim(name)) > 0),
    rfid_uid TEXT UNIQUE CHECK (length(trim(rfid_uid)) > 0),
    button_id TEXT UNIQUE CHECK (length(trim(button_id)) > 0)
);

-- 商品與庫存表。unit_weight_g 是單包重量，unit_price 是單價，stock_quantity 是庫存包數。
CREATE TABLE IF NOT EXISTS products (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL CHECK (length(trim(name)) > 0),
    unit_weight_g REAL NOT NULL CHECK (
        typeof(unit_weight_g) = 'real' AND unit_weight_g > 0
    ),
    unit_price INTEGER NOT NULL CHECK (typeof(unit_price) = 'integer' AND unit_price >= 0),
    stock_quantity INTEGER NOT NULL DEFAULT 0 CHECK (
        typeof(stock_quantity) = 'integer' AND stock_quantity >= 0
    )
);

-- B 更新秤重，C 切換登錄模式。兩邊共用 id = 1 的一筆資料。
CREATE TABLE IF NOT EXISTS scale_state (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    weight_g REAL NOT NULL DEFAULT 0,
    stable INTEGER NOT NULL DEFAULT 1,
    mode TEXT NOT NULL DEFAULT 'normal' CHECK (mode IN ('normal', 'register')),
    updated_at TEXT
);
INSERT OR IGNORE INTO scale_state (id) VALUES (1);

-- 異常與補貨事件表。event_type 是事件類型，status 是處理狀態，user_id 可記錄關聯的使用者。
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY,
    event_type TEXT NOT NULL CHECK (
        event_type IN ('unauthorized_removal', 'pending_review', 'restock')
    ),
    status TEXT NOT NULL CHECK (status IN ('pending', 'resolved', 'unclaimed')),
    user_id INTEGER REFERENCES users(id),
    occurred_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    weight_diff_g REAL,
    reason TEXT,
    photo_path TEXT
);

-- 取用交易表。user_id 是取用者，total_amount 是總金額，request_id 用來避免重複入帳。
CREATE TABLE IF NOT EXISTS transactions (
    id INTEGER PRIMARY KEY,
    request_id TEXT NOT NULL UNIQUE CHECK (length(trim(request_id)) > 0),
    user_id INTEGER NOT NULL REFERENCES users(id),
    event_id INTEGER UNIQUE REFERENCES events(id),
    occurred_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    total_amount INTEGER NOT NULL CHECK (typeof(total_amount) = 'integer' AND total_amount >= 0)
);

-- 交易品項明細。product_id 是品項，quantity 是包數，unit_price 是成交當時的單價。
CREATE TABLE IF NOT EXISTS transaction_items (
    transaction_id INTEGER NOT NULL REFERENCES transactions(id),
    product_id INTEGER NOT NULL REFERENCES products(id),
    quantity INTEGER NOT NULL CHECK (typeof(quantity) = 'integer' AND quantity > 0),
    unit_price INTEGER NOT NULL CHECK (typeof(unit_price) = 'integer' AND unit_price >= 0),
    PRIMARY KEY (transaction_id, product_id)
);

-- 補貨明細。event_id 對應補貨事件，product_id 和 quantity 記錄補了哪個商品及幾包。
CREATE TABLE IF NOT EXISTS restock_items (
    event_id INTEGER NOT NULL REFERENCES events(id),
    product_id INTEGER NOT NULL REFERENCES products(id),
    quantity INTEGER NOT NULL CHECK (typeof(quantity) = 'integer' AND quantity > 0),
    PRIMARY KEY (event_id, product_id)
);


-- 額外 RFID 卡片
CREATE TABLE IF NOT EXISTS rfid_cards (
    rfid_uid TEXT PRIMARY KEY NOT NULL
        CHECK (length(trim(rfid_uid)) > 0),
    user_id INTEGER NOT NULL
        REFERENCES users(id) ON DELETE CASCADE
);

-- Inventory losses and refunds (additive migration, no historical backfill).
CREATE TABLE IF NOT EXISTS loss_items (
    event_id INTEGER NOT NULL REFERENCES events(id),
    product_id INTEGER NOT NULL REFERENCES products(id),
    quantity INTEGER NOT NULL CHECK(typeof(quantity)='integer' AND quantity > 0),
    unit_price INTEGER NOT NULL CHECK(typeof(unit_price)='integer' AND unit_price >= 0),
    PRIMARY KEY(event_id, product_id)
);
CREATE TABLE IF NOT EXISTS loss_returns (
    event_id INTEGER PRIMARY KEY REFERENCES events(id),
    occurred_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
CREATE TABLE IF NOT EXISTS returns (
    id INTEGER PRIMARY KEY,
    request_id TEXT NOT NULL UNIQUE,
    user_id INTEGER NOT NULL REFERENCES users(id),
    event_id INTEGER UNIQUE REFERENCES events(id),
    occurred_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    total_refund INTEGER NOT NULL CHECK(typeof(total_refund)='integer' AND total_refund >= 0)
);
CREATE TABLE IF NOT EXISTS return_items (
    return_id INTEGER NOT NULL REFERENCES returns(id),
    transaction_id INTEGER NOT NULL,
    product_id INTEGER NOT NULL,
    quantity INTEGER NOT NULL CHECK(typeof(quantity)='integer' AND quantity > 0),
    unit_price INTEGER NOT NULL CHECK(typeof(unit_price)='integer' AND unit_price >= 0),
    PRIMARY KEY(return_id, transaction_id, product_id),
    FOREIGN KEY(transaction_id, product_id) REFERENCES transaction_items(transaction_id, product_id)
);
CREATE INDEX IF NOT EXISTS return_items_purchase_idx ON return_items(transaction_id, product_id);
