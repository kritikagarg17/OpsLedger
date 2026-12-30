import { useCallback, useEffect, useState } from "react";
import { api } from "./api.js";
import Approval from "./Approval.jsx";
import BreakIt from "./BreakIt.jsx";
import Chat from "./Chat.jsx";
import Ledger from "./Ledger.jsx";
import Trace from "./Trace.jsx";

const TABS = { ledger: "Orders and refunds", trace: "How it decided", breakit: "Try to break it", cases: "Human cases" };

export default function App() {
  const [state, setState] = useState(null);
  const [tab, setTab] = useState("ledger");
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [hidden, setHidden] = useState(null); // ID of a refund the user chose to decide later
  const [drill, setDrill] = useState({});
  const [sending, setSending] = useState("");

  const run = useCallback(async (label, path, body) => {
    setBusy(label);
    setError("");
    try {
      const next = await api(path, body);
      setState(next);
      return next;
    } catch (problem) {
      setError(problem.message);
    } finally {
      setBusy("");
    }
  }, []);

  useEffect(() => { run("load", "state"); }, [run]);

  // While a refund is running (or was cut off by a crash), keep checking until it is settled.
  const running = state?.running.length > 0;
  useEffect(() => {
    if (!running) return;
    const timer = setInterval(() => api("state").then(setState).catch(() => {}), 2000);
    return () => clearInterval(timer);
  }, [running]);

  async function send(text, chaos) {
    if (chaos && !state.chaos) await run("chat", "chaos", { on: true });
    setSending(text);
    await run("chat", "chat", { text });
    setSending("");
  }

  async function reset() {
    await run("reset", "reset", {});
    setDrill({});
    setHidden(null);
  }

  if (!state) {
    return <p className="loading">{error || "Opening the ledger. The free server can take up to a minute to wake up."}</p>;
  }
  const failed = state.audit.filter((a) => !a.ok);
  const pending = state.pending;

  return (
    <div className="app">
      <header>
        <h1>OpsLedger</h1>
        <p className="date">Store date {new Date(state.store_date).toLocaleDateString("en-IN", { day: "numeric", month: "long", year: "numeric" })}</p>
        <button className={`audit ${failed.length ? "bad" : ""}`} onClick={() => setTab("breakit")}>
          {failed.length ? `${failed.length} safety checks failing` : `All ${state.audit.length} safety checks pass`}
        </button>
        <label className="chaos">
          <input type="checkbox" role="switch" checked={state.chaos} disabled={!!busy}
            onChange={(e) => run("chaos", "chaos", { on: e.target.checked })} />
          Chaos Mode
        </label>
        <button className="plain" disabled={!!busy} onClick={reset}>Reset demo</button>
      </header>
      {error && <p className="error" role="alert">{error}</p>}

      <main>
        <Chat state={state} busy={busy} sending={sending} send={send} openTrace={() => setTab("trace")}
          review={pending && hidden === pending.id ? () => setHidden(null) : null} />
        <section className="sheet" aria-label="Records">
          <nav role="tablist">
            {Object.entries(TABS).map(([id, name]) => (
              <button key={id} role="tab" aria-selected={tab === id} onClick={() => setTab(id)}>
                {name}{id === "cases" && state.cases.length > 0 ? ` (${state.cases.length})` : ""}
              </button>
            ))}
          </nav>
          <div className="page" role="tabpanel">
            {tab === "ledger" && <Ledger state={state} />}
            {tab === "trace" && <Trace state={state} />}
            {tab === "breakit" && (
              <BreakIt state={state} busy={busy} drill={drill} send={send}
                run={async (name) => {
                  const next = await run(name, `drills/${name}`, {});
                  if (next) setDrill((d) => ({ ...d, [name]: next.drill }));
                }} />
            )}
            {tab === "cases" && <Cases cases={state.cases} />}
          </div>
        </section>
      </main>

      {pending && hidden !== pending.id && !sending && (
        <Approval pending={pending} busy={busy} later={() => setHidden(pending.id)}
          approve={() => run("approve", "approve", { id: pending.id, key: pending.key })}
          reject={() => run("reject", "reject", { id: pending.id })} />
      )}
    </div>
  );
}

function Cases({ cases }) {
  if (!cases.length) return <p className="empty">No cases yet. When the agent doesn't know something, or a refund fails, it opens one here for a person.</p>;
  return (
    <ul className="cases">
      {cases.map((c) => <li key={c.id}><strong>Case #{c.id}{c.order_id ? `, ${c.order_id}` : ""}</strong><p>{c.summary}</p></li>)}
    </ul>
  );
}
