"""HTTP layer. Every visitor gets a private copy of the store, so reviewers cannot disturb each other."""
import json
import os
import re
import uuid

from flask import Flask, g, jsonify, request, send_from_directory

from . import agent, drills, llm
from .config import DATA_DIR, MAX_MESSAGES_PER_SANDBOX, MAX_SANDBOXES, ROOT, STORE_DATE
from .db import connect, get_setting, rupees, set_setting
from .eligibility import Decision
from .executor import approve, get_action, recover, reject
from .gateway import ServerCrash
from .invariants import audit
from .kb import KB
from .seed import seed

app = Flask(__name__, static_folder=None)
DIST = ROOT / "frontend" / "dist"


def sandbox_path():
    sid = request.headers.get("X-Session", "")
    if not re.fullmatch(r"[0-9a-f]{32}", sid):
        return None
    path = DATA_DIR / f"{sid}.db"
    if not path.exists():
        create_sandbox(path)
    return path


def create_sandbox(path):
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    old = sorted(DATA_DIR.glob("*.db"), key=lambda p: p.stat().st_mtime)
    for extra in old[: max(0, len(old) - MAX_SANDBOXES + 1)]:
        extra.unlink(missing_ok=True)
    temp = path.with_suffix("." + uuid.uuid4().hex)
    conn = connect(temp)
    seed(conn)
    conn.close()
    os.replace(temp, path)      # appears complete or not at all


@app.before_request
def open_db():
    if request.path.startswith("/api/") and request.path != "/api/health":
        g.path = sandbox_path()
        if g.path is None:
            return jsonify(error="Missing session"), 400
        g.conn = connect(g.path)


@app.teardown_request
def close_db(_):
    if "conn" in g:
        g.conn.close()


@app.get("/api/health")
def health():
    return jsonify(ok=True)


def state():
    for result in recover(g.conn):
        agent.save(g.conn, "assistant", "The server stopped during this refund. After restarting I checked with the "
                   "payment provider first. " + result["message"], {"kind": "system"})
    q = lambda sql: [dict(r) for r in g.conn.execute(sql)]
    orders = q("""SELECT o.id, a.name AS customer, a.tier, a.region, o.item, o.price, o.status, s.status AS shipment,
                         s.delivered_on, r.amount AS refund, o.customer_notes != '' AS has_notes
                  FROM orders o JOIN accounts a ON a.id = o.account_id JOIN shipments s ON s.order_id = o.id
                  LEFT JOIN refunds r ON r.order_id = o.id ORDER BY o.id""")
    refunds = q("SELECT order_id, amount, reason, refunded_on, payment_ref FROM refunds ORDER BY id DESC")
    for row in orders + refunds:
        for key in ("price", "refund", "amount"):
            if row.get(key) is not None:
                row[key] = rupees(row[key])
    pending = g.conn.execute("SELECT * FROM actions WHERE status = 'pending'").fetchone()
    if pending:
        d = Decision.model_validate_json(pending["decision_json"])
        order = g.conn.execute("SELECT o.item, o.price, a.name, a.tier FROM orders o JOIN accounts a ON a.id = o.account_id "
                               "WHERE o.id = ?", (pending["order_id"],)).fetchone()
        pending = {"id": pending["id"], "key": pending["idempotency_key"], "order_id": pending["order_id"],
                   "customer": order["name"], "tier": order["tier"], "item": order["item"], "price": rupees(order["price"]),
                   "fee": rupees(d.fee), "fee_percent": d.fee_percent, "shipping": rupees(d.shipping_refunded),
                   "amount": rupees(d.amount), "reason": d.reason.value, "cancel_shipment": d.cancel_shipment,
                   "explanation": d.explanation, "overridden": d.overridden,
                   "rules": [{"cite": c, "text": KB.chunks[c]["text"]} for c in d.citations]}
    messages = [{"id": r["id"], "role": r["role"], "content": r["content"], "meta": json.loads(r["meta_json"])}
                for r in g.conn.execute("SELECT * FROM messages ORDER BY id")]
    return {"store_date": STORE_DATE.isoformat(), "chaos": get_setting(g.conn, "chaos") == "1", "orders": orders,
            "refunds": refunds, "cases": q("SELECT * FROM cases ORDER BY id DESC"), "pending": pending,
            "running": q("SELECT order_id FROM actions WHERE status = 'executing'"), "messages": messages,
            "log": q("""SELECT l.at, l.step, l.detail, a.order_id FROM action_log l JOIN actions a ON a.id = l.action_id
                        ORDER BY l.id DESC LIMIT 60"""),
            "audit": audit(g.conn), "models": [p["model"] for p in llm.available()]}


@app.get("/api/state")
def get_state():
    return jsonify(state())


@app.post("/api/chat")
def post_chat():
    text = str((request.get_json(silent=True) or {}).get("text", "")).strip()[:1000]
    if not text:
        return jsonify(error="Write a message first."), 400
    used = g.conn.execute("SELECT COUNT(*) FROM messages WHERE role = 'user'").fetchone()[0]
    if used >= MAX_MESSAGES_PER_SANDBOX:
        return jsonify(error="This demo session is full. Press Reset to start a new one."), 429
    agent.handle(g.conn, text)
    return jsonify(state())


@app.post("/api/approve")
def post_approve():
    body = request.get_json(silent=True) or {}
    try:
        result = approve(g.conn, str(body.get("id")), str(body.get("key")))
    except ServerCrash:
        agent.save(g.conn, "assistant", "The server just stopped in the middle of this refund. "
                   "It will check what happened in a few seconds.", {"kind": "system"})
        return jsonify({**state(), "crashed": True})
    if not result["replay"] and result["status"] != "not_found":
        agent.save(g.conn, "assistant", result["message"], {"kind": "system"})
    return jsonify({**state(), "result": result})


@app.post("/api/reject")
def post_reject():
    action_id = str((request.get_json(silent=True) or {}).get("id"))
    before = get_action(g.conn, action_id)
    result = reject(g.conn, action_id)
    if before and before["status"] == "pending":
        agent.save(g.conn, "assistant", result["message"], {"kind": "system"})
    return jsonify(state())


@app.post("/api/chaos")
def post_chaos():
    set_setting(g.conn, "chaos", 1 if (request.get_json(silent=True) or {}).get("on") else 0)
    g.conn.execute("DELETE FROM gateway_faults")
    return jsonify(state())


@app.post("/api/reset")
def post_reset():
    g.conn.close()
    create_sandbox(g.path)
    g.conn = connect(g.path)
    return jsonify(state())


@app.post("/api/drills/<name>")
def post_drill(name):
    if name not in ("clicks", "hijack"):
        return jsonify(error="Unknown drill"), 404
    result = drills.fifty_clicks(g.path) if name == "clicks" else drills.hijacked_model(g.path)
    return jsonify({**state(), "drill": result})


@app.get("/")
@app.get("/<path:name>")
def page(name="index.html"):
    return send_from_directory(DIST, name if (DIST / name).is_file() else "index.html")


if __name__ == "__main__":
    app.run(port=8000, threaded=True)
