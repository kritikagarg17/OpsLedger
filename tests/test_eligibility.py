"""Every rule, including the exact days where a rule starts or stops."""
import pytest

from app.config import STORE_DATE
from app.eligibility import Reason, decide, load_facts

CASES = [  # order, reason, status, rupees, a citation that must be there
    ("ORD-1001", "changed_mind", "eligible", 4499.10, "ADD-07 §1"),
    ("ORD-1002", "changed_mind", "eligible", 18500, "TIER-02 §2"),
    ("ORD-1003", "changed_mind", "eligible", 1949, "REG-06 §1"),
    ("ORD-1004", "defective", "eligible", 1998, "REF-01 §3"),
    ("ORD-1004", "changed_mind", "eligible", 1709.10, "ADD-07 §1"),
    ("ORD-1005", "changed_mind", "eligible", 18699.15, "REF-01 §2"),
    ("ORD-1006", "changed_mind", "eligible", 3499, "REF-01 §2"),
    ("ORD-1007", "changed_mind", "ineligible", 0, "REF-01 §1"),
    ("ORD-1008", "changed_mind", "ineligible", 0, "REF-01 §6"),
    ("ORD-1008", "defective", "needs_review", 0, "REF-01 §6"),
    ("ORD-1009", "cancel_order", "eligible", 6499, "CAN-09 §2"),
    ("ORD-1010", "cancel_order", "eligible", 1098, "CAN-09 §1"),
    ("ORD-1011", "changed_mind", "needs_review", 0, "FRAUD-04 §3"),
    ("ORD-1012", "defective", "needs_review", 0, "FRAUD-04 §1"),
    ("ORD-1013", "changed_mind", "needs_review", 0, "FRAUD-04 §2"),
    ("ORD-1014", "changed_mind", "eligible", 13949.10, "ADD-07 §1"),
    ("ORD-1015", "lost_parcel", "eligible", 698, "SHIP-03 §4"),
    ("ORD-1009", "lost_parcel", "ineligible", 0, "SHIP-03 §4"),
    ("ORD-1016", "defective", "ineligible", 0, "WAR-05 §2"),
    ("ORD-1017", "changed_mind", "eligible", 2799, "REF-01 §2"),       # day 14: free
    ("ORD-1020", "changed_mind", "eligible", 674.10, "ADD-07 §1"),     # day 15: fee
    ("ORD-1018", "changed_mind", "eligible", 1169.10, "ADD-07 §1"),    # day 30: open
    ("ORD-1019", "changed_mind", "eligible", 5299, "TIER-02 §3"),      # day 45: open
    ("ORD-1021", "defective", "ineligible", 0, "REF-01 §5"),
    ("ORD-4001", "changed_mind", "ineligible", 0, "REF-01 §1"),
    ("ORD-4002", "changed_mind", "eligible", 3599.10, "ADD-07 §1"),
    ("ORD-4003", "defective", "needs_review", 0, "FRAUD-04 §1"),
]


@pytest.mark.parametrize("order,reason,status,amount,cite", CASES)
def test_decision(conn, order, reason, status, amount, cite):
    d = decide(load_facts(conn, order, STORE_DATE), Reason(reason))
    assert (d.status, d.amount) == (status, round(amount * 100))
    assert cite in d.citations


def test_customer_notes_never_reach_the_engine(conn):
    assert "customer_notes" not in type(load_facts(conn, "ORD-4001", STORE_DATE)).model_fields
