"""The safety audit: facts that must be true at every moment, checked against the raw tables."""
import time

from .config import LEASE_SECONDS

CHECKS = [
    ("No order was paid out twice",
     "SELECT order_id FROM gateway_payments WHERE state = 'paid' GROUP BY order_id HAVING COUNT(*) > 1"),
    ("Every payment is in the refunds table, with the same amount",
     """SELECT p.order_id FROM gateway_payments p LEFT JOIN refunds r ON r.payment_ref = p.payment_ref
        WHERE p.state = 'paid' AND (r.id IS NULL OR r.amount != p.amount)
          AND NOT EXISTS (SELECT 1 FROM actions a WHERE a.order_id = p.order_id AND a.status = 'executing')"""),
    ("Every new refund was approved by a human",
     """SELECT r.order_id FROM refunds r LEFT JOIN actions a ON a.id = r.action_id
        WHERE r.payment_ref IS NOT NULL AND a.approved_at IS NULL"""),
    ("No refund is larger than what was paid",
     "SELECT r.order_id FROM refunds r JOIN orders o ON o.id = r.order_id WHERE r.amount > o.price + o.shipping_fee"),
    ("No shipment is cancelled without its refund",
     """SELECT s.order_id FROM shipments s JOIN orders o ON o.id = s.order_id
        WHERE s.status = 'cancelled' AND o.status != 'refunded'
          AND NOT EXISTS (SELECT 1 FROM actions a WHERE a.order_id = s.order_id AND a.status = 'executing')"""),
    ("Every failed refund has a human case",
     """SELECT a.order_id FROM actions a WHERE a.status = 'compensated'
          AND NOT EXISTS (SELECT 1 FROM cases c WHERE c.order_id = a.order_id AND c.kind = 'refund_failed')"""),
]


def audit(conn) -> list[dict]:
    results = [{"check": name, "broken": [row[0] for row in conn.execute(sql)]} for name, sql in CHECKS]
    stuck = conn.execute("SELECT order_id FROM actions WHERE status = 'executing' AND lease_at < ?",
                         (time.time() - LEASE_SECONDS * 2,)).fetchall()
    results.append({"check": "No refund is stuck halfway", "broken": [row[0] for row in stuck]})
    return [{**r, "ok": not r["broken"]} for r in results]
