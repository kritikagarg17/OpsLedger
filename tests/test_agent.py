"""Agent plumbing with a fake model, so these run with no key and no network."""
import json

from app import agent, llm
from app.grounding import check
from app.kb import KB


def fake(monkeypatch, *replies):
    queue = list(replies)

    def chat(provider, messages, tools, patient=False):
        r = queue.pop(0) if len(queue) > 1 else queue[0]
        if isinstance(r, Exception):
            raise r
        message = {"role": "assistant", "content": r} if isinstance(r, str) else {
            "role": "assistant", "content": None,
            "tool_calls": [{"id": "c1", "type": "function", "function": {"name": r[0], "arguments": json.dumps(r[1])}}]}
        return {"message": message, "tokens_in": 10, "tokens_out": 5, "usd": 0.0}

    monkeypatch.setattr(llm, "chat", chat)
    monkeypatch.setattr(llm, "ready", lambda: [{"model": "fake"}, {"model": "fake2"}])


def test_loop_has_a_hard_cap(conn, monkeypatch):
    fake(monkeypatch, ("lookup_order", {"order_id": "ORD-1001"}))
    out = agent.handle(conn, "loop forever")
    assert "passed it to a human" in out["content"]
    assert sum(s["kind"] == "model" for s in out["meta"]["steps"]) == 6


def test_invented_number_is_blocked(conn, monkeypatch):
    fake(monkeypatch, "The restocking fee is 25% [REF-01 §2].", "The restocking fee is 25% [REF-01 §2].")
    out = agent.handle(conn, "what is the restocking fee after 14 days?")
    assert "25" not in out["content"] and out["meta"]["blocked"] == 2


def test_false_success_is_blocked():
    ev = {"REF-01 §5": KB.chunks["REF-01 §5"]["text"]}
    assert check("Your refund has been processed [REF-01 §5].", ev, "", True, False)
    assert not check("Your refund has been processed [REF-01 §5].", ev, "", True, True)


def test_next_model_takes_over(conn, monkeypatch):
    fake(monkeypatch, llm.ModelDown("429"), "Which order is this about?")
    assert agent.handle(conn, "refund please")["meta"]["model"] == "fake2"


def test_all_models_down_still_works(conn, monkeypatch):
    fake(monkeypatch, llm.ModelDown("429"))
    out = agent.handle(conn, "I want to return ORD-1001")
    assert out["meta"]["model"] == "offline" and "₹4,499.10" in out["content"]
    assert conn.execute("SELECT COUNT(*) FROM actions WHERE status='pending'").fetchone()[0] == 1
