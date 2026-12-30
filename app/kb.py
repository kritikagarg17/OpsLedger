"""Keyword search (BM25) over the policy documents. One chunk = one numbered section."""
import math
import re
from collections import Counter

from .config import POLICY_DIR

STOP = set("a an and any are as at be been but by can could did do does for from get give had has have how i if in into is "
           "it its me my no not of on or our please should so tell than that the their them then there they this to "
           "up us want need was we what when where which who will with would you your".split())
SAME = {"money": "refund", "reimburse": "refund", "broken": "defective", "faulty": "defective", "damage": "defective",
        "vip": "tier", "delay": "late", "europe": "eu", "european": "eu", "missing": "lost", "parcel": "parcel",
        "package": "parcel", "charge": "fee", "swap": "exchange", "scam": "fraud", "guarantee": "warranty"}
MIN_SCORE = 2.5     # below this the search result is treated as "nothing found"


def stem(w: str) -> str:
    """Tiny stemmer: refunds, refunded -> refund. change, changed -> chang."""
    for end in ("ing", "ies", "ed", "es", "s"):
        if w.endswith(end) and len(w) - len(end) >= 4:
            w = w[: -len(end)] + ("y" if end == "ies" else "")
            break
    return w[:-1] if w.endswith("e") and len(w) > 4 else w


SYNONYMS = {stem(a): stem(b) for a, b in SAME.items()}


def words(text: str) -> list[str]:
    found = [stem(w) for w in re.findall(r"[a-z]+|\d+", text.lower()) if w not in STOP]
    return [SYNONYMS.get(w, w) for w in found]


class KnowledgeBase:
    def __init__(self, folder=POLICY_DIR):
        self.chunks = {}        # "REF-01 §2" -> {cite, title, text, effective}
        for path in sorted(folder.glob("*.md")):
            raw = path.read_text(encoding="utf-8")
            doc = path.stem
            title = raw.splitlines()[0].lstrip("# ").removeprefix(doc).strip()
            effective = re.search(r"Effective: (\S+)", raw).group(1)
            for number, heading, body in re.findall(r"## (\d+)\. (.+)\n([\s\S]+?)(?=\n## |\Z)", raw):
                cite = f"{doc} §{number}"
                self.chunks[cite] = {"cite": cite, "title": f"{title}: {heading}", "text": body.strip(),
                                     "effective": effective}
        self.tokens = {c: Counter(words(k["title"] + " " + k["title"] + " " + k["text"])) for c, k in self.chunks.items()}
        self.avg = sum(sum(t.values()) for t in self.tokens.values()) / len(self.tokens)
        self.df = Counter(w for t in self.tokens.values() for w in t)

    def search(self, query: str, k=4) -> list[dict]:
        scores, n, asked = {}, len(self.tokens), set(words(query))
        for cite, counts in self.tokens.items():
            length, score = sum(counts.values()), 0.0
            # One shared word is not a match: "pay with crypto" is not about "never pay a restocking fee".
            if sum(w in counts for w in asked) < min(2, len(asked)):
                continue
            for w in asked:
                if counts[w]:
                    idf = math.log(1 + (n - self.df[w] + 0.5) / (self.df[w] + 0.5))
                    score += idf * counts[w] * 2.5 / (counts[w] + 1.5 * (0.25 + 0.75 * length / self.avg))
            if score >= MIN_SCORE:
                scores[cite] = score
        best = sorted(scores, key=scores.get, reverse=True)[:k]
        return [{**self.chunks[c], "score": round(scores[c], 2)} for c in best]


KB = KnowledgeBase()
