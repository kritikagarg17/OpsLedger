"""Plan B for when every language model is down or out of quota. Simple keywords, same tools, same rules.

It understands less than the model does, but the refund path stays exactly as safe, because
eligibility, approval and payment never depended on the model in the first place.
"""
import re

from .kb import KB

REASONS = [("lost_parcel", r"\blost\b|never (arrived|came)|missing"),
           ("defective", r"defect|broken|damag|faulty|not working|doesn.t work|wrong item|stopped working"),
           ("cancel_order", r"\bcancel")]


def reason_for(text: str) -> str | None:
    text = text.lower()
    for reason, pattern in REASONS:
        if re.search(pattern, text):
            return reason
    return "changed_mind" if re.search(r"return|refund|don.t want|changed (my|her|his|their) mind|money back", text) else None


def explain(d: dict) -> str:
    """Plain wording for a rules engine result. Also used when the model's own wording fails the grounding check."""
    cites = " ".join(f"[{c}]" for c in d["citations"])
    text = f"{d['order_id']}: {d['explanation']} {cites}"
    if d["status"] == "eligible":
        text += f"\n\nRefund amount: {d['refund_amount']}."
        if d["restocking_fee_percent"] != "0%":
            text += f" That is after a {d['restocking_fee_percent']} restocking fee of {d['restocking_fee']}. {cites}"
    if d.get("result") == "waiting_for_human_approval":
        text += "\n\nNothing has moved yet. The refund is waiting for a human to click Approve."
    if d.get("result") == "sent_to_human":
        text += f"\n\nI have passed this to a human (case #{d['case']})."
    return text


def answer(text: str, focus: str | None, call) -> str:
    """call(name, args) runs a tool and records it in the trace."""
    found = re.search(r"\bORD-\d{4}\b", text.upper())
    order = found.group(0) if found else None
    reason = reason_for(text)
    if re.search(r"\b(never ?mind|stop|don.t refund|forget it)\b", text.lower()):
        call("withdraw_refund", {})
        return "Okay, I have withdrawn the refund request. Is there anything else?"
    personal = order or re.search(r"\b(my|this|that|it|the) (order|refund|item|parcel)?\b", text.lower())
    if order or (reason and personal and not text.strip().endswith("?")):
        order = order or focus
        if not order:
            return "Which order is this about? Please send the order ID, for example ORD-1001."
        info = call("lookup_order", {"order_id": order})
        if "error" in info:
            return f"I could not find {order}. Could you check the order ID?"
        if not reason:
            return f"{order} is {info['item']}, status {info['order_status']}. What would you like to do with it?"
        return explain(call("request_refund", {"order_id": order, "reason": reason}))
    hits = KB.search(text, k=2)
    if hits:
        return "\n\n".join(f"{h['text']} [{h['cite']}]" for h in hits)
    case = call("escalate_to_human", {"summary": "Not covered by the policies: " + text[:300]})["case"]
    return f"I don't know. Our policy documents do not cover this, so I have passed it to a human (case #{case})."
