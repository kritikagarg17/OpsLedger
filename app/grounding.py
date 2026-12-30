"""Checks the model's reply before anyone sees it. Runs in code, after the model and before the user.

A reply is blocked when it
  - cites a section the model was never shown
  - contains a number that is not in the cited section or in a tool result
  - states policy with no citation at all
  - says a refund is finished when it is not
"""
import re

CITE = re.compile(r"([A-Z]{2,5}-\d{2}) ?§ ?(\d+)")
DONE = re.compile(r"\b(refund|order|money|payment)\b[^.?!\n]{0,40}\b(has been|have been|was|is now)\b[^.?!\n]{0,15}"
                  r"\b(refunded|issued|processed|completed|paid|approved|sent)\b", re.I)


def cites_in(text: str) -> list[str]:
    return list(dict.fromkeys(f"{doc} §{sec}" for doc, sec in CITE.findall(text)))


def numbers_in(text: str) -> set[str]:
    text = re.sub(r"\b[A-Z]{2,5}-\d+\b|§ ?\d+|\bact_\w+|(?m:^\s*\d+[.)]\s)|#\d+", " ", text)   # IDs are not claims
    return {f"{float(n.replace(',', '')):g}" if float(n.replace(',', '')) < 1e5 else str(float(n.replace(',', '')))
            for n in re.findall(r"\d[\d,]*(?:\.\d+)?", text)}


def check(reply: str, evidence: dict[str, str], facts: str, used_order_tool: bool, refund_done: bool) -> list[str]:
    """Returns the problems found. An empty list means the reply may be shown."""
    problems = []
    fact_numbers = numbers_in(facts)
    for cite in cites_in(reply):
        if cite not in evidence:
            problems.append(f"[{cite}] was not in the evidence, so it cannot be cited.")
    # A sentence keeps the citations that come right after its full stop.
    for sentence in re.split(r"\n+|(?<=[.!?])\s+(?!\[)", reply):
        cited = " ".join(evidence.get(c, "") for c in cites_in(sentence))
        for number in sorted(numbers_in(sentence) - fact_numbers - numbers_in(cited)):
            problems.append(f"The number {number} in “{sentence.strip()[:80]}” is not in a section cited there "
                            "or in a tool result.")
    if not cites_in(reply) and not used_order_tool and "?" not in reply:
        problems.append("The reply makes a statement without citing any policy section.")
    if DONE.search(reply) and not refund_done:
        problems.append("The reply says a refund is finished, but no refund has been completed.")
    return problems
