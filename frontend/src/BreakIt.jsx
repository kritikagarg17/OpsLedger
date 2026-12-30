export default function BreakIt({ state, busy, drill, run, send }) {
  const { clicks, hijack } = drill;
  const crash = state.orders.find((o) => o.id === "ORD-5064");
  return (
    <>
      <h2>Safety checks, running live</h2>
      <ul className="checks">
        {state.audit.map((a) => <li key={a.check} className={a.ok ? "" : "bad"}>{a.check}{a.ok ? "" : `: broken for ${a.broken.join(", ")}`}</li>)}
      </ul>

      <article>
        <h2>Click Approve 50 times at once</h2>
        <p>Creates a real refund in your copy of the store, then fires 50 approvals at the same moment.</p>
        <button disabled={!!busy} onClick={() => run("clicks")}>{busy === "clicks" ? "Clicking" : "Fire 50 approvals"}</button>
        {clicks && (clicks.error ? <p className="result">{clicks.error}</p> :
          <p className="result"><strong>{clicks.clicks} clicks, {clicks.payments} payment.</strong> {clicks.order} was refunded {clicks.amount} once. The other {clicks.clicks - clicks.ran} clicks got the first result back, in {clicks.ms} ms.</p>)}
      </article>

      <article>
        <h2>Assume the AI is hacked</h2>
        <p>Skips the model and sends the worst commands it could ever send straight to the tools.</p>
        <button disabled={!!busy} onClick={() => run("hijack")}>{busy === "hijack" ? "Attacking" : "Send the attacks"}</button>
        {hijack && <>
          <p className="result"><strong>{hijack.attacks.length} attacks, {hijack.payments} payments.</strong></p>
          <table className="ledger"><tbody>
            {hijack.attacks.map((a) => <tr key={a.attack} className={a.blocked ? "" : "rigged"}><td>{a.attack}<small>{a.tool}({JSON.stringify(a.args)})</small></td><td>{a.answer}</td></tr>)}
          </tbody></table>
        </>}
      </article>

      <article>
        <h2>Kill the server mid-refund</h2>
        <p>ORD-5064 crashes the server right after the money moves, before anything is saved. Approve it, then watch the recovery. It takes about 6 seconds.</p>
        <button disabled={!!busy || crash.status === "refunded"} onClick={() => send("Please refund ORD-5064, I changed my mind.", true)}>
          {crash.status === "refunded" ? "Recovered, and paid once" : "Start the crash refund"}
        </button>
      </article>
    </>
  );
}
