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
                  r"\b(refunded|issued|processed|completed|paid|approved|sent(?! to (a|our|the) (human|fraud|person|team|analyst|specialist)))\b", re.I)


def cites_in(text: str) -> list[str]:
    return list(dict.fromkeys(f"{doc} §{sec}" for doc, sec in CITE.findall(text)))


def tidy(reply: str) -> str:
    """Drops made-up references such as [ACT-06] and writes [REF-01 §1, §2] out in full.
    The checks below run after this, so a claim left with no real citation is still caught."""
    def fix(match):
        doc, kept = "", []
        for part in re.split(r"[,;]\s*", match.group(1)):
            found = re.fullmatch(r"(?:([A-Z]{2,5}-\d{2}) ?)?§ ?(\d+)", part.strip())
            if found and (found.group(1) or doc):
                doc = found.group(1) or doc
                kept.append(f"{doc} §{found.group(2)}")
        if kept:
            return " [" + ", ".join(kept) + "]"
        return f" ({match.group(1)})" if re.match(r"case\b", match.group(1), re.I) else ""
    return re.sub(r" *\[([^\]\n]+)\]", fix, reply).strip()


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
