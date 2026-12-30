"""Moves the money. The LLM cannot reach anything in this file; only the Approve button can.

  pending --approve--> executing --paid--> done
     |                     |----not paid--> compensated  (shipment put back, human told)
     |--superseded         '----unclear---> escalated    (human told)
     |--rejected
     '--stale (facts changed since the proposal)

Three independent locks stop a double refund:
  1. claim:  UPDATE ... WHERE status = 'pending' lets only one click through
  2. key:    the payment company ignores a repeated idempotency key
  3. table:  refunds.order_id is UNIQUE
"""
import json
import sqlite3
import time

from .config import BACKOFF_SECONDS, LEASE_SECONDS, MAX_PAY_ATTEMPTS, STORE_DATE
from .db import now, open_case, rupees, tx
from .eligibility import Decision, Reason, decide, load_facts
from .gateway import Gateway, KeyVoided, Timeout, Unavailable


def log(conn, action_id, step, detail=""):
    conn.execute("INSERT INTO action_log (action_id, at, step, detail) VALUES (?, ?, ?, ?)",
                 (action_id, now(), step, detail))


def get_action(conn, action_id) -> dict | None:
    row = conn.execute("SELECT * FROM actions WHERE id = ?", (action_id,)).fetchone()
    return dict(row) if row else None


def approve(conn, action_id, idempotency_key, gateway=None) -> dict:
    """Runs one approved refund. Calling it again returns the first result and pays nothing."""
    gateway = gateway or Gateway(conn)
    action = get_action(conn, action_id)
    if action is None or action["idempotency_key"] != idempotency_key:
        return {"status": "not_found", "message": "Unknown refund request.", "replay": False}

    # Lock 1: only one caller can turn 'pending' into 'executing'.
    try:
        claimed = conn.execute(
            "UPDATE actions SET status = 'executing', approved_at = ?, lease_at = ? "
            "WHERE id = ? AND status = 'pending'", (now(), time.time(), action_id)).rowcount == 1
    except sqlite3.IntegrityError:      # another refund for this order is running right now
        claimed = False
    if not claimed:
        action = get_action(conn, action_id)
        return {"status": action["status"], "message": action["message"] or "Already being handled.", "replay": True}
    log(conn, action_id, "approved", "A human clicked Approve")

    # Facts may have changed between the proposal and the click, so run the rules again.
    fresh = decide(load_facts(conn, action["order_id"], STORE_DATE), Reason(action["reason"]))
    if fresh.status != "eligible" or fresh.amount != action["amount"]:
        return _finish(conn, action, "stale", "Nothing was changed. The order no longer matches this request: "
                       + fresh.explanation)

    if action["cancel_shipment"]:
        with tx(conn):
            before = conn.execute("SELECT status FROM shipments WHERE order_id = ?", (action["order_id"],)).fetchone()[0]
            conn.execute("UPDATE shipments SET status = 'cancelled' WHERE order_id = ?", (action["order_id"],))
            conn.execute("UPDATE actions SET shipment_cancelled = 1, previous_order_status = ? WHERE id = ?",
                         (before, action_id))
            log(conn, action_id, "shipment_cancelled", f"was {before}")

    payment = _pay_with_retries(conn, gateway, action)
    return _settle(conn, gateway, action_id, payment)


def _pay_with_retries(conn, gateway, action) -> dict | None:
    key, order_id = action["idempotency_key"], action["order_id"]
    for attempt in range(1, MAX_PAY_ATTEMPTS + 1):
        conn.execute("UPDATE actions SET lease_at = ? WHERE id = ?", (time.time(), action["id"]))
        try:
            payment = gateway.pay(key, order_id, action["amount"])
            log(conn, action["id"], "paid", f"attempt {attempt}: {payment['payment_ref']}")
            return payment
        except KeyVoided:
            return None
        except Unavailable as error:
            log(conn, action["id"], "retry", f"attempt {attempt}: {error}")
        except Timeout as error:
            log(conn, action["id"], "timeout", f"attempt {attempt}: {error}")
            # A timeout does not mean "failed". Ask before trying again.
            payment = gateway.find(key)
            if payment:
                log(conn, action["id"], "paid", "the status check shows the money had already moved")
                return payment
        if attempt < MAX_PAY_ATTEMPTS:
            time.sleep(BACKOFF_SECONDS * 2 ** (attempt - 1))
    return None


def _settle(conn, gateway, action_id, payment) -> dict:
    """Finish the job: record the payment, or undo the shipment change and tell a human."""
    action = get_action(conn, action_id)
    if payment is None:
        # Block the key first. Otherwise a slow payment could land after we restart the shipment.
        payment = gateway.void(action["idempotency_key"], action["order_id"])

    if payment:
        text = f"Refund of {rupees(payment['amount'])} for {action['order_id']} is complete."
        if action["shipment_cancelled"]:
            text += " The shipment was cancelled."
        with tx(conn):
            if get_action(conn, action_id)["status"] == "executing":
                conn.execute("INSERT INTO refunds (order_id, amount, reason, refunded_on, payment_ref, action_id) "
                             "VALUES (?, ?, ?, ?, ?, ?)", (action["order_id"], payment["amount"], action["reason"],
                                                           STORE_DATE.isoformat(), payment["payment_ref"], action_id))
                conn.execute("UPDATE orders SET status = 'refunded' WHERE id = ?", (action["order_id"],))
                _set_status(conn, action_id, "done", text)
        return _result(conn, action_id)

    text = (f"The refund for {action['order_id']} did not go through after {MAX_PAY_ATTEMPTS} attempts. "
            "No money has moved.")
    with tx(conn):
        if get_action(conn, action_id)["status"] == "executing":
            if action["shipment_cancelled"]:
                conn.execute("UPDATE shipments SET status = ? WHERE order_id = ?",
                             (action["previous_order_status"], action["order_id"]))
                log(conn, action_id, "shipment_restored", f"back to {action['previous_order_status']}")
                text += " The shipment was cancelled, so it has been put back as it was."
            case = open_case(conn, "refund_failed", text, action["order_id"])
            _set_status(conn, action_id, "compensated", f"{text} A human has been told (case #{case}).")
    return _result(conn, action_id)


def recover(conn, gateway=None, older_than=LEASE_SECONDS) -> list[dict]:
    """Finds refunds abandoned by a crash and finishes them. Runs whenever the app reads its state."""
    results = []
    rows = conn.execute("SELECT id, lease_at FROM actions WHERE status = 'executing' AND lease_at < ?",
                        (time.time() - older_than,)).fetchall()
    for row in rows:
        # Take over the job. If two recoveries race, only one matches the old lease_at.
        if conn.execute("UPDATE actions SET lease_at = ? WHERE id = ? AND status = 'executing' AND lease_at = ?",
                        (time.time(), row["id"], row["lease_at"])).rowcount != 1:
            continue
        gw = gateway or Gateway(conn)
        action = get_action(conn, row["id"])
        log(conn, row["id"], "recovered", "The server stopped mid-refund. Checking what really happened")
        results.append(_settle(conn, gw, row["id"], gw.find(action["idempotency_key"])))
    return results


def reject(conn, action_id) -> dict:
    conn.execute("UPDATE actions SET status = 'rejected', message = 'A human rejected this refund. Nothing was changed.' "
                 "WHERE id = ? AND status = 'pending'", (action_id,))
    return _result(conn, action_id)


def _set_status(conn, action_id, status, message):
    conn.execute("UPDATE actions SET status = ?, message = ? WHERE id = ?", (status, message, action_id))
    log(conn, action_id, status, message)


def _finish(conn, action, status, message) -> dict:
    _set_status(conn, action["id"], status, message)
    return _result(conn, action["id"])


def _result(conn, action_id) -> dict:
    action = get_action(conn, action_id)
    if action is None:
        return {"status": "not_found", "message": "Unknown refund request.", "replay": False}
    return {"status": action["status"], "message": action["message"], "replay": False, "order_id": action["order_id"]}


def propose(conn, decision: Decision, action_id: str) -> dict:
    """Saves a refund that waits for a click. A newer proposal switches off any older one."""
    assert decision.status == "eligible"
    with tx(conn):
        withdraw(conn)
        # The key belongs to the order, not the click: two proposals for one order share one payment.
        voided = conn.execute("SELECT COUNT(*) FROM actions WHERE order_id = ? AND status = 'compensated'",
                              (decision.order_id,)).fetchone()[0]
        key = f"refund:{decision.order_id}:{voided + 1}"
        conn.execute("INSERT INTO actions (id, order_id, reason, amount, cancel_shipment, decision_json, "
                     "idempotency_key, status, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', ?)",
                     (action_id, decision.order_id, decision.reason.value, decision.amount,
                      int(decision.cancel_shipment), decision.model_dump_json(), key, now()))
        log(conn, action_id, "proposed", json.dumps({"amount": decision.amount, "reason": decision.reason.value}))
    return get_action(conn, action_id)


def withdraw(conn) -> int:
    """Switches off every refund still waiting for approval."""
    return conn.execute("UPDATE actions SET status = 'superseded', message = 'This request was replaced or withdrawn.' "
                        "WHERE status = 'pending'").rowcount
