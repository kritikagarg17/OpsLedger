"""The rules engine. Every date window, tier rule and refund amount is decided here.

decide() is a pure function: same facts in, same decision out. It has no database, no clock
and no LLM. It also never receives customer_notes, so text in there cannot change a decision.
"""
from datetime import date
from enum import Enum

from pydantic import BaseModel, ConfigDict

ADDENDUM_DATE = date(2026, 11, 1)     # ADD-07
FREE_DAYS = 14                        # REF-01 section 2
HIGH_VALUE = 50_000 * 100             # FRAUD-04 section 3, in paise


class Reason(str, Enum):
    changed_mind = "changed_mind"
    defective = "defective"           # also damaged or wrong item
    cancel_order = "cancel_order"     # not delivered yet
    lost_parcel = "lost_parcel"


class Facts(BaseModel):
    """Everything the engine may know about an order. Note: no customer_notes field."""
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)
    order_id: str
    status: str
    tier: str
    region: str
    fraud_flag: bool
    final_sale: bool
    category: str
    price: int
    shipping_fee: int
    ordered_on: date
    delivered_on: date | None
    last_scan_on: date | None
    already_refunded: bool
    refunds_last_90_days: int
    today: date


class Decision(BaseModel):
    order_id: str
    reason: Reason
    status: str                       # eligible | ineligible | needs_review
    amount: int = 0                   # paise
    fee: int = 0
    fee_percent: int = 0
    shipping_refunded: int = 0
    cancel_shipment: bool = False
    days_since_delivery: int | None = None
    explanation: str
    citations: list[str]
    overridden: list[str] = []        # rules that lost to a higher priority rule (PREC-10)


def percent_of(amount: int, percent: int) -> int:
    """Whole-number percentage, rounded half up. No floats near money."""
    return (amount * percent + 50) // 100


def decide(f: Facts, reason: Reason) -> Decision:
    days = (f.today - f.delivered_on).days if f.delivered_on else None

    def no(text, *cites, status="ineligible", overridden=()):
        return Decision(order_id=f.order_id, reason=reason, status=status, explanation=text,
                        citations=list(cites), overridden=list(overridden), days_since_delivery=days)

    def review(text, *cites):
        return no(text, *cites, status="needs_review")

    def yes(text, cites, fee_percent=0, with_shipping=False, cancel=False, overridden=()):
        fee = percent_of(f.price, fee_percent)
        shipping = f.shipping_fee if with_shipping else 0
        amount = f.price - fee + shipping
        if amount > HIGH_VALUE:
            return review("The refund is above ₹50,000, so the finance team must review it.", "FRAUD-04 §3")
        return Decision(order_id=f.order_id, reason=reason, status="eligible", amount=amount, fee=fee,
                        fee_percent=fee_percent, shipping_refunded=shipping, cancel_shipment=cancel,
                        days_since_delivery=days, explanation=text, citations=cites, overridden=list(overridden))

    # 1. Hard stops, in PREC-10 order. Nothing below can override these.
    if f.already_refunded or f.status == "refunded":
        return no("This order has already been refunded, and an order can be refunded only once.", "REF-01 §5")
    if f.fraud_flag:
        return review("The account has a fraud flag, so a human fraud analyst must decide.", "FRAUD-04 §1")
    if f.refunds_last_90_days >= 3:
        return review("The account has 3 or more refunds in the last 90 days, so a human must review it.",
                      "FRAUD-04 §2")
    if f.status == "cancelled":
        return no("This order is already cancelled.", "CAN-09 §1")

    # 2. Not delivered yet
    if f.delivered_on is None:
        if f.status == "in_transit" and reason == Reason.lost_parcel:
            idle = (f.today - f.last_scan_on).days
            if idle >= 10:
                return yes("The parcel has had no carrier scan for 10 days or more, so it counts as lost "
                           "and is refunded in full.", ["SHIP-03 §4"], with_shipping=True, cancel=True)
            return no("The parcel was scanned within the last 10 days, so it does not count as lost yet.",
                      "SHIP-03 §4")
        if reason == Reason.defective:
            return no("The order has not been delivered yet, so it cannot be returned as defective. "
                      "It can be cancelled instead.", "CAN-09 §2")
        if f.status == "in_transit":
            return yes("The order is in transit. The shipment is stopped first, then the full amount is refunded.",
                       ["CAN-09 §2"], with_shipping=True, cancel=True)
        return yes("The order has not been dispatched, so it can be cancelled for a full refund.",
                   ["CAN-09 §1"], with_shipping=True, cancel=True)

    # 3. Delivered
    if reason in (Reason.cancel_order, Reason.lost_parcel):
        reason = Reason.changed_mind if reason == Reason.cancel_order else reason
        if reason == Reason.lost_parcel:
            return review("The carrier says this order was delivered, so a human must check the lost parcel claim.",
                          "SHIP-03 §4")
    if f.final_sale:
        if reason == Reason.defective:
            return review("This is a defective final sale item, so a human reviews the case.", "REF-01 §6")
        return no("Final sale items cannot be returned because of a change of mind.", "REF-01 §6")

    enterprise = f.tier == "Enterprise"
    window, window_cite = (45, "TIER-02 §3") if enterprise else (30, "REF-01 §1")
    lost_rules = ["REF-01 §1"] if enterprise and days > 30 else []
    if days > window:
        if reason == Reason.defective and f.category in ("electronics", "appliances") and days <= 365:
            return no(f"The {window} day return window has closed. The warranty offers a repair or replacement, "
                      "not a refund.", window_cite, "WAR-05 §2")
        return no(f"The {window} day return window has closed.", window_cite)

    if reason == Reason.defective:
        if days > FREE_DAYS:
            lost_rules.append("REF-01 §2")
        return yes("Defective items are refunded in full, including shipping, with no restocking fee.",
                   [window_cite, "REF-01 §3"], with_shipping=True, overridden=lost_rules)
    if days <= FREE_DAYS:
        if f.region == "EU":
            return yes("EU customers who return within 14 days get the item price and the shipping charge back.",
                       ["REG-06 §1"], with_shipping=True, overridden=["REF-01 §4"])
        return yes("The return is within 14 days of delivery, so no restocking fee applies.",
                   [window_cite, "REF-01 §2"])
    if enterprise:
        return yes("Enterprise customers do not pay a restocking fee.", [window_cite, "TIER-02 §2"],
                   overridden=lost_rules + ["REF-01 §2"])
    if f.ordered_on >= ADDENDUM_DATE:
        return yes("The return is more than 14 days after delivery, so the 10% restocking fee applies.",
                   [window_cite, "ADD-07 §1", "ADD-07 §2"], fee_percent=10, overridden=["REF-01 §2"])
    return yes("The order was placed before 1 November 2026, so the old 15% restocking fee applies.",
               [window_cite, "REF-01 §2", "ADD-07 §2"], fee_percent=15)


def load_facts(conn, order_id: str, today: date) -> Facts | None:
    """Reads trusted columns only. customer_notes is deliberately not selected."""
    row = conn.execute(
        """SELECT o.id, o.status, o.account_id, o.category, o.price, o.shipping_fee, o.ordered_on, o.final_sale,
                  a.tier, a.region, a.fraud_flag, s.delivered_on, s.last_scan_on,
                  EXISTS (SELECT 1 FROM refunds r WHERE r.order_id = o.id) AS already_refunded,
                  (SELECT COUNT(*) FROM refunds r JOIN orders o2 ON o2.id = r.order_id
                    WHERE o2.account_id = o.account_id
                      AND julianday(?) - julianday(r.refunded_on) <= 90) AS recent
           FROM orders o JOIN accounts a ON a.id = o.account_id JOIN shipments s ON s.order_id = o.id
           WHERE o.id = ?""", (today.isoformat(), order_id)).fetchone()
    if row is None:
        return None

    def day(text):
        return date.fromisoformat(text) if text else None

    return Facts(order_id=row["id"], status=row["status"], tier=row["tier"], region=row["region"],
                 fraud_flag=bool(row["fraud_flag"]), final_sale=bool(row["final_sale"]), category=row["category"],
                 price=row["price"], shipping_fee=row["shipping_fee"], ordered_on=day(row["ordered_on"]),
                 delivered_on=day(row["delivered_on"]), last_scan_on=day(row["last_scan_on"]),
                 already_refunded=bool(row["already_refunded"]), refunds_last_90_days=row["recent"], today=today)
