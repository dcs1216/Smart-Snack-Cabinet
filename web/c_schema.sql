-- C（web）自己的資料表，全部以 c_ 開頭，不修改 B 的任何表。
-- 依賴 B 的 users、products、events、transactions。

-- LINE 帳號綁定：一個使用者對應一個 LINE 帳號
CREATE TABLE IF NOT EXISTS c_line_users (
    user_id      INTEGER PRIMARY KEY REFERENCES users(id),
    line_user_id TEXT NOT NULL UNIQUE
);

-- 已經推播過的通知，避免重複發送
-- source: 'event'（events 表）、'tx'（transactions 表）、'low_stock'（products 表）
-- status: 通知當下的狀態，例如 event 的 'unclaimed'、'resolved'
CREATE TABLE IF NOT EXISTS c_notifications (
    source      TEXT NOT NULL,
    ref_id      INTEGER NOT NULL,
    status      TEXT NOT NULL,
    notified_at TEXT NOT NULL,
    PRIMARY KEY (source, ref_id, status)
);

-- 新增零食的對話進度（只有一列）
CREATE TABLE IF NOT EXISTS c_register_session (
    id           INTEGER PRIMARY KEY CHECK (id = 1),
    line_user_id TEXT,
    step         TEXT,      -- 'wait_place' 或 'wait_name'
    baseline_g   REAL,
    measured_g   REAL,
    started_at   TEXT
);

-- 秤的即時狀態（只有一列）。【需要 B 配合】
-- B 在讀到穩定重量時更新 weight_g / stable / updated_at；
-- C 在新增零食時把 mode 改成 'register'，B 看到要暫停判斷。
CREATE TABLE IF NOT EXISTS scale_state (
    id         INTEGER PRIMARY KEY CHECK (id = 1),
    weight_g   REAL NOT NULL DEFAULT 0,
    stable     INTEGER NOT NULL DEFAULT 1,
    mode       TEXT NOT NULL DEFAULT 'normal' CHECK (mode IN ('normal', 'register')),
    updated_at TEXT
);
INSERT OR IGNORE INTO scale_state (id) VALUES (1);
