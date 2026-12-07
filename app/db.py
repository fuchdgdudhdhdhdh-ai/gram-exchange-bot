"""SQLite: один процесс, одно соединение, все изменения денег — в транзакциях."""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id          INTEGER PRIMARY KEY,
    username    TEXT NOT NULL DEFAULT '',
    first_name  TEXT NOT NULL DEFAULT '',
    balance     INTEGER NOT NULL DEFAULT 0 CHECK (balance >= 0),
    total_in    INTEGER NOT NULL DEFAULT 0,
    referrer_id INTEGER,
    tickets     INTEGER NOT NULL DEFAULT 0,
    created_at  INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS users_referrer ON users(referrer_id);

CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);

CREATE TABLE IF NOT EXISTS rates (
    day     TEXT PRIMARY KEY,
    rate    INTEGER NOT NULL,
    set_by  INTEGER NOT NULL,
    set_at  INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS deposits (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    tx_hash     TEXT NOT NULL UNIQUE,
    source      TEXT NOT NULL,
    amount      INTEGER NOT NULL,
    comment     TEXT NOT NULL,
    user_id     INTEGER,
    created_at  INTEGER NOT NULL
);

-- история всех изменений балансов
CREATE TABLE IF NOT EXISTS ledger (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER NOT NULL,
    amount      INTEGER NOT NULL,
    kind        TEXT NOT NULL,
    ref_id      INTEGER,
    note        TEXT NOT NULL DEFAULT '',
    created_at  INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS sells (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER NOT NULL,
    amount      INTEGER NOT NULL,
    rate        INTEGER NOT NULL,
    payout      INTEGER NOT NULL,
    phone       TEXT NOT NULL,
    bank        TEXT NOT NULL,
    name        TEXT NOT NULL,
    status      TEXT NOT NULL DEFAULT 'pending',
    reason      TEXT NOT NULL DEFAULT '',
    client_key  TEXT NOT NULL,
    reminded    INTEGER NOT NULL DEFAULT 0,
    created_at  INTEGER NOT NULL,
    closed_at   INTEGER,
    closed_by   INTEGER,
    UNIQUE (user_id, client_key)
);

CREATE TABLE IF NOT EXISTS orders (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    amount      INTEGER NOT NULL,
    rate        INTEGER NOT NULL,
    status      TEXT NOT NULL DEFAULT 'open',
    created_by  INTEGER NOT NULL,
    created_at  INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS buys (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id       INTEGER NOT NULL,
    want          INTEGER NOT NULL,
    status        TEXT NOT NULL,
    order_id      INTEGER,
    requisites    TEXT NOT NULL DEFAULT '',
    receipt_file  TEXT NOT NULL DEFAULT '',
    receipt_uid   TEXT NOT NULL DEFAULT '',
    address       TEXT NOT NULL DEFAULT '',
    address_draft TEXT NOT NULL DEFAULT '',
    reason        TEXT NOT NULL DEFAULT '',
    deadline      INTEGER,
    reminders     INTEGER NOT NULL DEFAULT 0,
    created_at    INTEGER NOT NULL,
    changed_at    INTEGER NOT NULL
);
-- не больше одной незавершённой покупки на человека
CREATE UNIQUE INDEX IF NOT EXISTS buys_one_active ON buys(user_id)
    WHERE status NOT IN ('done', 'cancelled', 'rejected');

-- кому какой ордер уже не предлагать
CREATE TABLE IF NOT EXISTS declined (
    user_id  INTEGER NOT NULL,
    order_id INTEGER NOT NULL,
    PRIMARY KEY (user_id, order_id)
);

-- чего бот ждёт от админа следующим сообщением
CREATE TABLE IF NOT EXISTS admin_input (
    admin_id   INTEGER PRIMARY KEY,
    kind       TEXT NOT NULL,
    ref_id     INTEGER,
    draft      TEXT NOT NULL DEFAULT '',
    created_at INTEGER NOT NULL
);

-- очередь уведомлений: не теряются при перезапуске
CREATE TABLE IF NOT EXISTS outbox (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id  INTEGER NOT NULL,
    method   TEXT NOT NULL,
    payload  TEXT NOT NULL,
    status   TEXT NOT NULL DEFAULT 'new',
    attempts INTEGER NOT NULL DEFAULT 0,
    next_at  INTEGER NOT NULL DEFAULT 0,
    created_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS outbox_due ON outbox(status, id);
"""


class Database:
    def __init__(self, path: str):
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(path, isolation_level=None, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA synchronous=FULL")
        self.conn.execute("PRAGMA busy_timeout=5000")
        self.conn.executescript(SCHEMA)

    @contextmanager
    def tx(self):
        """Транзакция. Вложенные вызовы присоединяются к внешней."""
        if self.conn.in_transaction:
            yield
            return
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            yield
        except BaseException:
            self.conn.execute("ROLLBACK")
            raise
        else:
            self.conn.execute("COMMIT")

    def run(self, sql: str, *args) -> sqlite3.Cursor:
        return self.conn.execute(sql, args)

    def one(self, sql: str, *args) -> sqlite3.Row | None:
        return self.conn.execute(sql, args).fetchone()

    def all(self, sql: str, *args) -> list[sqlite3.Row]:
        return self.conn.execute(sql, args).fetchall()

    def get(self, key: str, default: str | None = None) -> str | None:
        row = self.one("SELECT value FROM settings WHERE key = ?", key)
        return row["value"] if row else default

    def put(self, key: str, value) -> None:
        self.run(
            "INSERT INTO settings(key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            key, str(value),
        )

    def close(self) -> None:
        self.conn.close()
