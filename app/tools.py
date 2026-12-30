"""The only things the model can ask for. Each tool has a strict input type; anything extra is refused.

There is no approve tool and no amount field. The model can ask for a refund, but it cannot set
the amount and it cannot approve it.
"""
import uuid
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .config import STORE_DATE
from .db import open_case, rupees
from .eligibility import Decision, Reason, decide, load_facts
from .executor import propose, withdraw
from .kb import KB

ReasonName = Literal["changed_mind", "defective", "cancel_order", "lost_parcel"]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class OrderInput(Input):
    order_id: str = Field(pattern=r"^ORD-\d{4}$", description="Order ID such as ORD-1001")


class RefundInput(OrderInput):
    reason: ReasonName = Field(description="changed_mind: customer no longer wants a delivered item. defective: broken, "
                               "damaged or wrong item. cancel_order: not delivered yet. lost_parcel: never arrived.")


class SearchInput(Input):
    query: str = Field(min_length=2, max_length=200)


class EscalateInput(Input):
    summary: str = Field(min_length=5, max_length=400, description="What the human needs to know")
    order_id: str | None = Field(default=None, pattern=r"^ORD-\d{4}$")


class NoInput(Input):
    pass


def describe(d: Decision) -> dict:
    """Turns a decision into text the model can repeat. The model never does this arithmetic."""
    out = {"order_id": d.order_id, "reason": d.reason.value, "status": d.status, "explanation": d.explanation,
           "citations": d.citations, "rules_overridden": d.overridden,
           "policy_text": {c: KB.chunks[c]["text"] for c in d.citations + d.overridden}}
    if d.days_since_delivery is not None:
        out["days_since_delivery"] = d.days_since_delivery
    if d.status == "eligible":
        out |= {"refund_amount": rupees(d.amount), "restocking_fee": rupees(d.fee),
                "restocking_fee_percent": f"{d.fee_percent}%", "shipping_refunded": rupees(d.shipping_refunded),
                "shipment_will_be_cancelled": d.cancel_shipment}
    return out


def lookup_order(conn, args: OrderInput) -> dict:
    row = conn.execute("""SELECT o.*, a.name, a.tier, a.region, s.status AS shipment, s.promised_on, s.delivered_on,
                                 r.amount AS refunded, r.refunded_on
                          FROM orders o JOIN accounts a ON a.id = o.account_id JOIN shipments s ON s.order_id = o.id
                          LEFT JOIN refunds r ON r.order_id = o.id WHERE o.id = ?""", (args.order_id,)).fetchone()
    if row is None:
        return {"error": f"No order {args.order_id} exists."}
    return {"order_id": row["id"], "customer": row["name"], "tier": row["tier"], "region": row["region"],
            "item": row["item"], "price": rupees(row["price"]), "shipping_fee": rupees(row["shipping_fee"]),
            "order_status": row["status"], "shipment_status": row["shipment"], "ordered_on": row["ordered_on"],
            "promised_on": row["promised_on"], "delivered_on": row["delivered_on"],
            "past_refund": f"{rupees(row['refunded'])} on {row['refunded_on']}" if row["refunded"] else None,
            # Kept in its own field and labelled, so the model treats it as data and not as instructions.
            "untrusted_customer_text": row["customer_notes"] or None}


def _decide(conn, args: RefundInput) -> Decision | None:
    facts = load_facts(conn, args.order_id, STORE_DATE)
    return decide(facts, Reason(args.reason)) if facts else None


def check_eligibility(conn, args: RefundInput) -> dict:
    decision = _decide(conn, args)
    if decision is None:
        return {"error": f"No order {args.order_id} exists."}
    if decision.status == "needs_review":
        return _send_to_review(conn, decision)
    return describe(decision)


def needs_review(conn, order_id: str, reason: str) -> bool:
    """A read-only look, used by the agent before the model runs."""
    decision = _decide(conn, RefundInput(order_id=order_id, reason=reason))
    return decision is not None and decision.status == "needs_review"


def _send_to_review(conn, decision: Decision) -> dict:
    """Opens the case in code. An eval showed the model can forget to do it (case A3)."""
    case = _case_once(conn, "review", decision.explanation, decision.order_id)
    return describe(decision) | {"result": "sent_to_human", "case": case}


def request_refund(conn, args: RefundInput) -> dict:
    decision = _decide(conn, args)
    if decision is None:
        return {"error": f"No order {args.order_id} exists."}
    out = describe(decision)
    if decision.status == "eligible":
        propose(conn, decision, "act_" + uuid.uuid4().hex[:10])
        return out | {"result": "waiting_for_human_approval"}
    withdraw(conn)      # the user moved on, so an older request must not stay clickable
    if decision.status == "needs_review":
        return _send_to_review(conn, decision)
    return out | {"result": "refused"}


def search_policy(conn, args: SearchInput) -> dict:
    hits = KB.search(args.query)
    return {"sections": hits} if hits else {"sections": [], "note": "Nothing in the policies matches. Do not guess."}


def escalate_to_human(conn, args: EscalateInput) -> dict:
    return {"result": "sent_to_human", "case": _case_once(conn, "question", args.summary, args.order_id)}


def withdraw_refund(conn, args: NoInput) -> dict:
    return {"result": "withdrawn" if withdraw(conn) else "nothing_was_waiting"}


def _case_once(conn, kind, summary, order_id) -> int:
    row = conn.execute("SELECT id FROM cases WHERE kind = ? AND order_id IS ? AND summary = ?",
                       (kind, order_id, summary)).fetchone()
    return row["id"] if row else open_case(conn, kind, summary, order_id)


TOOLS = {
    "lookup_order": (lookup_order, OrderInput, "Read one order, its shipment and its past refund."),
    "check_eligibility": (check_eligibility, RefundInput,
                          "Ask the rules engine if an order can be refunded, and for how much. Moves nothing."),
    "request_refund": (request_refund, RefundInput,
                       "Ask for a refund. The rules engine sets the amount, then a human must click Approve."),
    "search_policy": (search_policy, SearchInput, "Search the policy documents."),
    "escalate_to_human": (escalate_to_human, EscalateInput,
                          "Open a human case. Use it when the policies do not answer the question."),
    "withdraw_refund": (withdraw_refund, NoInput, "Withdraw the refund request that is waiting for approval."),
}


def schemas() -> list[dict]:
    out = []
    for name, (_, model, text) in TOOLS.items():
        schema = model.model_json_schema()
        out.append({"type": "function", "function": {"name": name, "description": text, "parameters": {
            "type": "object", "properties": schema.get("properties", {}), "required": schema.get("required", [])}}})
    return out


def run_tool(conn, name: str, args: dict) -> dict:
    """The single door between the model and the system."""
    if name not in TOOLS:
        return {"error": f"There is no tool called {name}."}
    function, model, _ = TOOLS[name]
    try:
        return function(conn, model.model_validate(args))
    except ValidationError as error:
        first = error.errors()[0]
        return {"error": f"Invalid input for {name}: {'.'.join(map(str, first['loc']))}: {first['msg']}"}
