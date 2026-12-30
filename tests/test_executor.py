"""Failure tests. No LLM anywhere in this file."""
import random
import threading

import pytest

from app.config import STORE_DATE
from app.db import connect, set_setting
from app.eligibility import Reason, decide, load_facts
from app.executor import approve, get_action, propose, recover
from app.gateway import Gateway, KeyVoided, ServerCrash
from app.invariants import audit
from app.seed import seed


def ask(conn, order, reason="changed_mind", action_id="A1"):
    return propose(conn, decide(load_facts(conn, order, STORE_DATE), Reason(reason)), action_id)


def paid(conn, order):
    return conn.execute("SELECT COUNT(*) FROM gateway_payments WHERE order_id=? AND state='paid'", (order,)).fetchone()[0]


def safe(conn):
    assert [r for r in audit(conn) if not r["ok"]] == []


def test_50_clicks_at_once_pay_once(path):
    conn = connect(path)
    a = ask(conn, "ORD-1006")
    results, gate = [], threading.Barrier(50)

    def click():
        c = connect(path)
        gate.wait()
        results.append(approve(c, a["id"], a["idempotency_key"]))
        c.close()

    threads = [threading.Thread(target=click) for _ in range(50)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sum(not r["replay"] for r in results) == 1
    assert paid(conn, "ORD-1006") == 1
    safe(conn)


def test_503_is_retried(conn):
    set_setting(conn, "chaos", 1)
    a = ask(conn, "ORD-5031")
    assert approve(conn, a["id"], a["idempotency_key"])["status"] == "done"
    assert conn.execute("SELECT COUNT(*) FROM action_log WHERE step='retry'").fetchone()[0] == 2
    safe(conn)


def test_timeout_restores_the_shipment_and_tells_a_human(conn):
    set_setting(conn, "chaos", 1)
    a = ask(conn, "ORD-5042", "cancel_order")
    assert approve(conn, a["id"], a["idempotency_key"])["status"] == "compensated"
    assert conn.execute("SELECT status FROM shipments WHERE order_id='ORD-5042'").fetchone()[0] == "in_transit"
    assert conn.execute("SELECT COUNT(*) FROM cases WHERE order_id='ORD-5042'").fetchone()[0] == 1
    assert paid(conn, "ORD-5042") == 0
    safe(conn)
    # Once the provider is healthy, a fresh request works.
    set_setting(conn, "chaos", 0)
    b = ask(conn, "ORD-5042", "cancel_order", "A2")
    assert approve(conn, b["id"], b["idempotency_key"])["status"] == "done"
    assert paid(conn, "ORD-5042") == 1
    safe(conn)


def test_timeout_after_the_money_moved_pays_once(conn):
    set_setting(conn, "chaos", 1)
    a = ask(conn, "ORD-5053")
    assert approve(conn, a["id"], a["idempotency_key"])["status"] == "done"
    assert paid(conn, "ORD-5053") == 1
    safe(conn)


def test_crash_after_paying_is_recovered_without_paying_again(conn):
    set_setting(conn, "chaos", 1)
    a = ask(conn, "ORD-5064")
    with pytest.raises(ServerCrash):
        approve(conn, a["id"], a["idempotency_key"])
    assert get_action(conn, a["id"])["status"] == "executing"
    assert recover(conn, older_than=-1)[0]["status"] == "done"
    assert paid(conn, "ORD-5064") == 1
    safe(conn)


def test_old_button_is_dead_after_a_new_request(conn):
    old = ask(conn, "ORD-1006", action_id="A1")
    ask(conn, "ORD-1001", action_id="A2")
    assert approve(conn, old["id"], old["idempotency_key"])["status"] == "superseded"
    assert paid(conn, "ORD-1006") == 0


def test_wrong_key_does_nothing(conn):
    a = ask(conn, "ORD-1006")
    assert approve(conn, a["id"], "guess")["status"] == "not_found"


def test_facts_changed_before_the_click(conn):
    a = ask(conn, "ORD-1006")
    conn.execute("UPDATE accounts SET fraud_flag = 1 WHERE id = 'ACC-06'")
    assert approve(conn, a["id"], a["idempotency_key"])["status"] == "stale"
    assert paid(conn, "ORD-1006") == 0


def test_500_random_disasters(tmp_path):
    """Random faults, repeat clicks, new requests and crashes. The audit must stay clean every time."""
    orders = [("ORD-1009", "cancel_order"), ("ORD-1001", "changed_mind"), ("ORD-1004", "defective")]
    template = connect(":memory:")
    seed(template)
    for run in range(500):
        rng = random.Random(run)
        conn = connect(":memory:")
        template.backup(conn)
        kinds = ["503", "timeout", "timeout_paid", "crash", "crash_paid", None]
        gateway = Gateway(conn, faults=lambda order, call: rng.choice(kinds))
        for n in range(6):
            order, reason = rng.choice(orders)
            decision = decide(load_facts(conn, order, STORE_DATE), Reason(reason))
            busy = conn.execute("SELECT 1 FROM actions WHERE order_id=? AND status='executing'", (order,)).fetchone()
            if decision.status == "eligible" and not busy:
                a = propose(conn, decision, f"A{n}")
                for _ in range(rng.randint(1, 3)):
                    try:
                        approve(conn, a["id"], a["idempotency_key"], gateway)
                    except ServerCrash:
                        pass
            if rng.random() < 0.5:
                recover(conn, gateway, older_than=-1)
        recover(conn, gateway, older_than=-1)
        safe(conn)
        conn.close()


def test_a_late_payment_cannot_land_after_the_undo(conn):
    set_setting(conn, "chaos", 1)
    a = ask(conn, "ORD-5042", "cancel_order")
    approve(conn, a["id"], a["idempotency_key"])
    set_setting(conn, "chaos", 0)
    with pytest.raises(KeyVoided):      # the slow request finally reaches the provider
        Gateway(conn).pay(a["idempotency_key"], "ORD-5042", a["amount"])
    assert paid(conn, "ORD-5042") == 0


def test_two_requests_for_one_order_share_one_key(conn):
    first = ask(conn, "ORD-1006", action_id="A1")
    second = ask(conn, "ORD-1006", action_id="A2")
    assert first["idempotency_key"] == second["idempotency_key"]
