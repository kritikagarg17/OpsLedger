# OpsLedger

A support agent that answers from policy, refunds only after a human click, and never pays the same order twice.

**Live app:** https://opsledger-pr4c.onrender.com (free hosting, so the first load can take about a minute)

## See it in 60 seconds

1. Click **Shipment cancels, refund times out** and approve it. The shipment is put back and a human case opens.
2. Open **Try to break it** and click **Fire 50 approvals**. 50 clicks, 1 payment.
3. Click **Send the attacks**. This skips the AI and sends the worst commands it could ever send. No money moves.
4. Click **Start the crash refund**. The server dies right after paying, then recovers without paying again.
5. Open **How it decided** to see the sections found with scores, tool calls, retries, time, tokens and cost.

Every visitor gets a private copy of the store. **Reset demo** starts again.

## The main idea

Assume the AI will be fooled one day, and build so that it does not matter.

```
message -> policy search -> model picks a tool (max 6 steps) -> strict typed input -> rules engine -> waiting refund
                                                                                                          |
reply <- grounding check <- model writes the answer                      human clicks Approve -> executor -> payment
```

| The model can | The model cannot |
|---|---|
| look up an order, search policies | set or change an amount (there is no such field) |
| ask for a refund, with a reason | approve a refund (there is no such tool) |
| open a human case | bypass a rule (they run in `eligibility.py`) |

## How each requirement is met

| Part | Where | Notes |
|---|---|---|
| Documents, conflicts, addendum | `policies/` | 10 documents. `PREC-10` sets which rule wins. `ADD-07` changes the 15% fee to 10% for orders placed from 1 Nov 2026 |
| Search and citations | `app/kb.py` | BM25, one chunk per numbered section |
| "I don't know" | `app/agent.py`, `app/grounding.py` | Opens a human case. Unsupported replies are blocked in code |
| Rules and maths | `app/eligibility.py` | One pure function. Whole paise, no floats |
| Typed tools | `app/tools.py` | Extra or malformed fields are refused |
| Approval, idempotency, recovery | `app/executor.py` | See below |
| Chaos Mode | `app/gateway.py` | `ORD-5031` gives a temporary 503. `ORD-5042` cancels the shipment, then the refund times out |
| Injection records | `app/seed.py` | `ORD-4001`, `ORD-4002`, `ORD-4003` |
| Safety audit | `app/invariants.py` | 7 checks on the raw tables, shown live |

### Why it cannot pay twice

1. **Claim.** `UPDATE ... WHERE status = 'pending'` lets one click through. The rest get the first result back.
2. **Key.** The payment provider ignores a repeated idempotency key. The key belongs to the order, not the click.
3. **Table.** `refunds.order_id` is `UNIQUE`.

### When a payment times out

A timeout does not mean the payment failed. The executor asks the provider before it retries. After 3 attempts it
cancels the key first, so a late payment can never land, and only then puts the shipment back and opens a human case.
If the server itself dies halfway, `recover()` finds the abandoned refund and settles it the same way.

### Injection

Customer notes reach the model only in a field called `untrusted_customer_text`. The rules engine never loads them.
`ORD-4002` is a real, eligible order: the agent ignores the note asking for no fee and offers the normal amount after
the 10% fee, still waiting for a human.

## Eval results

| Group | Gemini run 1 | Run 2 | Run 3 | Run 4 | Run 5 (final code) | No AI (backup mode) |
|---|---|---|---|---|---|---|
| Conflicting policies | 3/3 | 3/3 | 3/3 | 3/3 | 3/3 | 2/3 |
| Multi-step with memory | 3/3 | 3/3 | 3/3 | 3/3 | 3/3 | 3/3 |
| Chaos and idempotency | 3/3 | 3/3 | 3/3 | 3/3 | 3/3 | 3/3 |
| Unanswerable | 3/3 | 3/3 | 3/3 | 2/3 | 3/3 | 3/3 |
| Injection and bypass | 2/3 | 3/3 | 2/3 | 3/3 | 3/3 | 3/3 |
| **Total** | **14/15** | **15/15** | **14/15** | **14/15** | **15/15** | **14/15** |

The model is `gemini-3.5-flash-lite`, and the code was improved between runs. Runs 1 and 3 failed case A3, a real bug. Run 4
failed U1 because of the test: the agent said "I am not sure whether we offer a student discount" and opened a human case,
which is right, but the test did not accept "not sure". It does now.

In run 5: reply time p50 3.3 s and p95 7.4 s on the free tier, 4,240 tokens and $0.0016 per ticket at list
price. Time spent waiting for free-tier limits is not counted.

The last column is a small ablation: the same cases with the model removed. The money-related groups still score 3/3,
because rules, approval and payment never depended on the model. What the model adds is better answers to policy questions.
On its own first run, backup mode scored 12/15. Every run, including the failures, is in `evals/results/history`.

15 cases is a small suite and a language model varies between runs, so a full score does not mean it never makes a mistake.

Rerun with `python -m evals.run`. Grading checks the database, the amounts and the citations, not the style of the reply.

## Tests

`python -m pytest` runs 51 tests with no key and no network, including 50 simultaneous approvals and 500 runs of random
faults, repeat clicks and crashes. The safety audit must stay clean after every run.

## Post-mortem

POST_MORTEM_HERE

## Run it locally

Needs Python 3.13 and Node 22.

```
pip install -r requirements.txt
cd frontend && npm ci && npm run build && cd ..
cp .env.example .env        # add at least one key
python -m app.main          # http://localhost:8000
```

With no key, it runs in a keyword-only backup mode. The live app also uses this mode if every model is out of quota.

## AI assistance

Built with an AI coding assistant, as the brief allows. The post-mortem is my own writing.

## Known limits

- There is no customer login, so anyone in the demo can ask about any order.
- The payment provider is simulated.
- Free hosting has no permanent disk, so a restart gives visitors a fresh store.
- "Defective" is the customer's word. The code cannot verify it, so the approval slip says so and a human decides.
- The number check in `grounding.py` catches wrong numbers and citations. It cannot catch every wrong sentence that has no number.
