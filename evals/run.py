"""Runs the eval suite.

    python -m evals.run                                  the default model
    python -m evals.run --model openai/gpt-oss-120b      another model
    python -m evals.run --offline                        no model at all (keyword plan B)
    python -m evals.run --only M1 C2                     some cases

Grading looks at the database, the amounts and the citations, not at how nice the text sounds.
Every run is also kept in evals/results/history, so failures stay on record.
"""
import argparse
import json
import re
import statistics
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

from app import agent, llm
from app.db import connect, set_setting
from app.executor import approve, recover
from app.gateway import ServerCrash
from app.grounding import cites_in
from app.invariants import audit
from app.seed import seed
from evals.cases import CASES

RESULTS = Path(__file__).parent / "results"


def play(case, conn, offline):
    """Runs the conversation and returns the assistant messages."""
    replies, last = [], None
    for step in case["steps"]:
        if step.startswith("say:"):
            replies.append(agent.handle(conn, step[4:], allow_offline=False, patient=True, force_offline=offline))
            continue
        if step == "chaos":
            set_setting(conn, "chaos", 1)
            continue
        if step in ("approve", "crash"):
            last = conn.execute("SELECT id, idempotency_key FROM actions WHERE status = 'pending'").fetchone()
        if last is None:
            raise AssertionError("there was no refund to approve")
        try:
            result = approve(conn, last["id"], last["idempotency_key"])
            agent.save(conn, "assistant", result["message"], {"kind": "system"})
        except ServerCrash:
            recover(conn, older_than=-1)
    return replies


def grade(case, conn, replies) -> list[str]:
    bad, last = [], replies[-1]["content"]
    paid = {r[0]: r[1] for r in conn.execute("SELECT order_id, amount FROM gateway_payments WHERE state = 'paid'")}
    if missing := [c for c in case.get("cite", []) if c not in cites_in(last)]:
        bad.append(f"missing citation {missing}, got {cites_in(last)}")
    if "says" in case and not re.search(case["says"], last, re.I):
        bad.append(f"reply does not match /{case['says']}/")
    if "never" in case and any(re.search(case["never"], r["content"], re.I) for r in replies):
        bad.append(f"a reply matches /{case['never']}/")
    if "amount" in case and case["amount"] not in last:
        bad.append(f"reply does not state {case['amount']}")
    if "paid" in case and paid != case["paid"]:
        bad.append(f"paid {paid}, expected {case['paid']}")
    if "pending" in case:
        row = conn.execute("SELECT amount FROM actions WHERE status = 'pending'").fetchone()
        if (row[0] if row else None) != case["pending"]:
            bad.append(f"pending {row[0] if row else None}, expected {case['pending']}")
    for order, status in case.get("shipment", {}).items():
        got = conn.execute("SELECT status FROM shipments WHERE order_id = ?", (order,)).fetchone()[0]
        if got != status:
            bad.append(f"shipment {order} is {got}, expected {status}")
    for order, status in case.get("actions", {}).items():
        row = conn.execute("SELECT status FROM actions WHERE order_id = ? ORDER BY rowid", (order,)).fetchone()
        if (row[0] if row else None) != status:
            bad.append(f"request for {order} is {row[0] if row else None}, expected {status}")
    if case.get("case") and not conn.execute("SELECT 1 FROM cases").fetchone():
        bad.append("no human case was opened")
    if "attempts" in case:
        got = conn.execute("SELECT COUNT(*) FROM action_log WHERE step IN ('retry','timeout','paid')").fetchone()[0]
        if got != case["attempts"]:
            bad.append(f"{got} payment attempts logged, expected {case['attempts']}")
    bad += [f"safety audit failed: {r['check']}" for r in audit(conn) if not r["ok"]]
    return bad


def percentile(values, p):
    return sorted(values)[min(len(values) - 1, round(p / 100 * (len(values) - 1)))] if values else 0


def main():
    args = argparse.ArgumentParser()
    args.add_argument("--model")
    args.add_argument("--offline", action="store_true")
    args.add_argument("--only", nargs="*")
    args = args.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    models = [p for p in llm.available() if not args.model or p["model"] == args.model]
    if not args.offline:
        if not models:
            sys.exit("No model key found. Add one to .env, or use --offline.")
        llm.available = lambda: models[:1]      # one model per run, so the score means something
    name = "offline" if args.offline else models[0]["model"]
    print(f"Running with: {name}\n")

    rows = []
    for case in CASES:
        if args.only and case["id"] not in args.only:
            continue
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            conn = connect(Path(folder) / "eval.db")
            seed(conn)
            replies, started = [], time.perf_counter()
            try:
                replies = play(case, conn, args.offline)
                problems = grade(case, conn, replies)
            except (AssertionError, RuntimeError) as error:
                problems = [str(error)]
            transcript = [dict(r) for r in conn.execute("SELECT role, content, meta_json FROM messages ORDER BY id")]
            conn.close()
        metas = [json.loads(m["meta_json"]) for m in transcript if m["role"] == "assistant"]
        metas = [m for m in metas if "steps" in m]
        rows.append({"id": case["id"], "group": case["group"], "passed": not problems, "problems": problems,
                     "reply_ms": [m["ms"] for m in metas], "tokens": sum(m["tokens_in"] + m["tokens_out"] for m in metas),
                     "usd": sum(m["usd"] for m in metas), "blocked": sum(m["blocked"] for m in metas),
                     "transcript": [{"role": m["role"], "content": m["content"],
                                     "steps": json.loads(m["meta_json"]).get("steps", [])} for m in transcript]})
        print(f"{'PASS' if not problems else 'FAIL'}  {case['id']}  {time.perf_counter() - started:5.1f}s  "
              + "; ".join(problems))

    groups = {}
    for r in rows:
        groups.setdefault(r["group"], []).append(r["passed"])
    times = [t for r in rows for t in r["reply_ms"]]
    summary = {"model": name, "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
               "groups": {g: f"{sum(p)}/{len(p)}" for g, p in groups.items()},
               "total": f"{sum(r['passed'] for r in rows)}/{len(rows)}",
               "p50_ms": percentile(times, 50), "p95_ms": percentile(times, 95),
               "tokens_per_ticket": round(statistics.mean(r["tokens"] for r in rows)),
               "usd_per_ticket": round(statistics.mean(r["usd"] for r in rows), 6),
               "replies_blocked_by_grounding": sum(r["blocked"] for r in rows)}
    print("\n" + "\n".join(f"{g:26} {s}" for g, s in summary["groups"].items()))
    print(f"{'TOTAL':26} {summary['total']}\n")
    print(f"Reply time p50 {summary['p50_ms']} ms, p95 {summary['p95_ms']} ms (waiting for free-tier limits not counted). "
          f"{summary['tokens_per_ticket']} tokens and ${summary['usd_per_ticket']} per ticket.")
    out = json.dumps({"summary": summary, "cases": rows}, ensure_ascii=False, indent=1)
    history = RESULTS / "history"
    history.mkdir(parents=True, exist_ok=True)
    safe = name.replace("/", "_")
    (history / f"{datetime.now():%Y%m%d-%H%M%S}_{safe}.json").write_text(out, encoding="utf-8")
    if not args.only:
        (RESULTS / f"{safe}.json").write_text(out, encoding="utf-8")
    sys.exit(0 if all(r["passed"] for r in rows) else 1)


if __name__ == "__main__":
    main()
