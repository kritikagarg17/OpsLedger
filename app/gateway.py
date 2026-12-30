"""A pretend payment company, plus the faults that Chaos Mode switches on.

Real payment APIs offer the same four things: pay with an idempotency key, look a payment up by key,
cancel a key so it can never pay later, and fail in annoying ways.
"""
import uuid

from .db import get_setting, tx

# The two fixed test orders the brief asks for ...
TEMPORARY_503 = "ORD-5031"      # 503 on the first two calls, then works
REFUND_TIMEOUT = "ORD-5042"     # the shipment cancels, but the refund always times out and never pays
# ... and two harder ones.
PAID_BUT_TIMED_OUT = "ORD-5053"  # the money moves, but we never hear back
CRASH_AFTER_PAY = "ORD-5064"     # our own server dies right after the money moves


class Unavailable(Exception):
    """HTTP 503: nothing happened, safe to try again."""


class Timeout(Exception):
    """No answer. The money may or may not have moved."""


class KeyVoided(Exception):
    """This key was cancelled, so it can never pay."""


class ServerCrash(BaseException):
    """Pretends the process was killed. BaseException, so no normal 'except Exception' can hide it."""


class Gateway:
    def __init__(self, conn, faults=None):
        self.conn = conn
        self.faults = faults    # tests can pass a function(order_id, call_number) -> fault name

    def _fault(self, order_id):
        with tx(self.conn):
            self.conn.execute("INSERT INTO gateway_faults VALUES (?, 1) "
                              "ON CONFLICT(order_id) DO UPDATE SET calls = calls + 1", (order_id,))
            call = self.conn.execute("SELECT calls FROM gateway_faults WHERE order_id = ?", (order_id,)).fetchone()[0]
        if self.faults:
            return self.faults(order_id, call)
        if get_setting(self.conn, "chaos") != "1":
            return None
        if order_id == TEMPORARY_503:
            return "503" if call <= 2 else None
        return {REFUND_TIMEOUT: "timeout", PAID_BUT_TIMED_OUT: "timeout_paid",
                CRASH_AFTER_PAY: "crash_paid"}.get(order_id)

    def pay(self, key, order_id, amount) -> dict:
        """Same key twice = same payment back, never a second one."""
        fault = self._fault(order_id)
        if fault == "503":
            raise Unavailable("503 Service Unavailable")
        if fault == "timeout":
            raise Timeout("no answer from the payment provider")
        if fault == "crash":
            raise ServerCrash()
        with tx(self.conn):
            self.conn.execute("INSERT OR IGNORE INTO gateway_payments VALUES (?, ?, ?, ?, 'paid')",
                              (key, "pay_" + uuid.uuid4().hex[:10], order_id, amount))
            row = dict(self.conn.execute("SELECT * FROM gateway_payments WHERE idempotency_key = ?",
                                         (key,)).fetchone())
        if row["state"] == "void":
            raise KeyVoided(key)
        if fault == "timeout_paid":
            raise Timeout("no answer from the payment provider")
        if fault == "crash_paid":
            raise ServerCrash()
        return row

    def find(self, key) -> dict | None:
        """Was this key paid? Used after a timeout, when we cannot know from the call itself."""
        row = self.conn.execute("SELECT * FROM gateway_payments WHERE idempotency_key = ? AND state = 'paid'",
                                (key,)).fetchone()
        return dict(row) if row else None

    def void(self, key, order_id) -> dict | None:
        """Block the key so a late payment can never land. If it was already paid, return that payment."""
        with tx(self.conn):
            self.conn.execute("INSERT OR IGNORE INTO gateway_payments VALUES (?, '', ?, 0, 'void')", (key, order_id))
        return self.find(key)
