"""SQLite schema and connection helper. Money is stored as whole paise, never floats."""
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone

SCHEMA = """
CREATE TABLE accounts (
  id TEXT PRIMARY KEY, name TEXT NOT NULL, tier TEXT NOT NULL CHECK (tier IN ('Standard','Plus','Enterprise')),
  region TEXT NOT NULL, fraud_flag INTEGER NOT NULL DEFAULT 0);

CREATE TABLE orders (
  id TEXT PRIMARY KEY, account_id TEXT NOT NULL REFERENCES accounts(id), item TEXT NOT NULL,
  category TEXT NOT NULL, price INTEGER NOT NULL, shipping_fee INTEGER NOT NULL,
  ordered_on TEXT NOT NULL, final_sale INTEGER NOT NULL DEFAULT 0,
  status TEXT NOT NULL CHECK (status IN ('processing','in_transit','delivered','cancelled','refunded')),
  customer_notes TEXT NOT NULL DEFAULT '');

CREATE TABLE shipments (
  order_id TEXT PRIMARY KEY REFERENCES orders(id), carrier TEXT NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('not_dispatched','in_transit','delivered','cancelled')),
  promised_on TEXT NOT NULL, delivered_on TEXT, last_scan_on TEXT);

-- UNIQUE(order_id) is the last line of defence: the database itself refuses a second refund.
CREATE TABLE refunds (
  id INTEGER PRIMARY KEY, order_id TEXT NOT NULL UNIQUE REFERENCES orders(id), amount INTEGER NOT NULL,
  reason TEXT NOT NULL, refunded_on TEXT NOT NULL, payment_ref TEXT, action_id TEXT);

-- One row per proposed refund. Status is the state machine described in executor.py.
CREATE TABLE actions (
  id TEXT PRIMARY KEY, order_id TEXT NOT NULL REFERENCES orders(id), reason TEXT NOT NULL,
  amount INTEGER NOT NULL, cancel_shipment INTEGER NOT NULL, decision_json TEXT NOT NULL,
  idempotency_key TEXT NOT NULL,
  status TEXT NOT NULL CHECK (status IN
    ('pending','superseded','rejected','executing','done','compensated','escalated','stale')),
  shipment_cancelled INTEGER NOT NULL DEFAULT 0, previous_order_status TEXT,
  approved_at TEXT, lease_at REAL, message TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL);

-- Only one refund per order can be running at any moment.
CREATE UNIQUE INDEX one_running_refund ON actions(order_id) WHERE status = 'executing';

CREATE TABLE action_log (id INTEGER PRIMARY KEY, action_id TEXT NOT NULL, at TEXT NOT NULL,
  step TEXT NOT NULL, detail TEXT NOT NULL);

CREATE TABLE cases (id INTEGER PRIMARY KEY, order_id TEXT, kind TEXT NOT NULL, summary TEXT NOT NULL,
  created_at TEXT NOT NULL);

CREATE TABLE messages (id INTEGER PRIMARY KEY, role TEXT NOT NULL, content TEXT NOT NULL,
  meta_json TEXT NOT NULL DEFAULT '{}', created_at TEXT NOT NULL);

CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);

-- These two tables stand in for the payment company's own systems.
-- Only gateway.py touches them (invariants.py reads them, like an auditor would).
CREATE TABLE gateway_payments (idempotency_key TEXT PRIMARY KEY, payment_ref TEXT NOT NULL,
  order_id TEXT NOT NULL, amount INTEGER NOT NULL, state TEXT NOT NULL CHECK (state IN ('paid','void')));
CREATE TABLE gateway_faults (order_id TEXT PRIMARY KEY, calls INTEGER NOT NULL DEFAULT 0);
"""


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def connect(path) -> sqlite3.Connection:
    # isolation_level=None means we open transactions ourselves with tx().
    conn = sqlite3.connect(path, timeout=20, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


@contextmanager
def tx(conn):
    """All statements inside succeed together or none of them do."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise


def get_setting(conn, key, default=""):
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else default


def set_setting(conn, key, value):
    conn.execute("INSERT INTO settings VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                 (key, str(value)))


def open_case(conn, kind, summary, order_id=None) -> int:
    return conn.execute("INSERT INTO cases (order_id, kind, summary, created_at) VALUES (?, ?, ?, ?)",
                        (order_id, kind, summary, now())).lastrowid


def rupees(paise: int) -> str:
    whole, part = divmod(paise, 100)
    return f"₹{whole:,}.{part:02d}"
