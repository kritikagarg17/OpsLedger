const pick = (list, p) => [...list].sort((a, b) => a - b)[Math.round((p / 100) * (list.length - 1))];

export default function Trace({ state }) {
  const answers = state.messages.filter((m) => m.meta.steps);
  if (!answers.length) return <p className="empty">Send a message, and every step behind the answer appears here: the policy sections found, each tool call, and the checks on the reply.</p>;
  const times = answers.map((m) => m.meta.ms);
  const sum = (key) => answers.reduce((total, m) => total + m.meta[key], 0);
  return (
    <>
      <h2>This conversation</h2>
      <dl className="stats">
        <div><dt>Typical reply (p50)</dt><dd>{(pick(times, 50) / 1000).toFixed(1)}s</dd></div>
        <div><dt>Slow reply (p95)</dt><dd>{(pick(times, 95) / 1000).toFixed(1)}s</dd></div>
        <div><dt>Tokens</dt><dd>{(sum("tokens_in") + sum("tokens_out")).toLocaleString("en-IN")}</dd></div>
        <div><dt>Cost at list price</dt><dd>${sum("usd").toFixed(5)}</dd></div>
        <div><dt>Replies blocked and fixed</dt><dd>{sum("blocked")}</dd></div>
      </dl>
      {[...answers].reverse().map((m) => (
        <details key={m.id} className="turn" open={m === answers.at(-1)}>
          <summary>{m.content.slice(0, 90)}{m.content.length > 90 ? "…" : ""}</summary>
          <ol>{m.meta.steps.map((s, i) => <Step key={i} step={s} />)}</ol>
        </details>
      ))}
      {state.log.length > 0 && <>
        <h2>Refund log</h2>
        <div className="scroll"><table className="ledger"><tbody>
          {state.log.map((l, i) => <tr key={i} className={["retry", "timeout"].includes(l.step) ? "rigged" : ""}><td>{l.at.slice(11, 23)}</td><td className="nowrap">{l.order_id}</td><td>{l.step.replace("_", " ")}</td><td>{l.detail}</td></tr>)}
        </tbody></table></div>
      </>}
    </>
  );
}

function Step({ step }) {
  const failed = step.kind === "check" && step.output !== "passed";
  return (
    <li className={failed ? "debit" : ""}>
      <span>{{ search: "Searched the policies", model: `Asked ${step.name}`, tool: `Ran ${step.name}`, check: failed ? "Blocked the reply" : "Reply passed the grounding check" }[step.kind]}</span>
      <span className="ms">{step.ms} ms{step.tokens_in ? `, ${step.tokens_in + step.tokens_out} tokens` : ""}</span>
      {step.kind === "search"
        ? <ul>{step.output.length ? step.output.map((o) => <li key={o.cite}>{o.cite} {o.title} (score {o.score})</li>) : <li>Nothing matched</li>}</ul>
        : step.output !== "passed" && <pre>{step.input ? `input  ${JSON.stringify(step.input)}\n` : ""}{typeof step.output === "string" ? step.output : JSON.stringify(step.output, null, 1)}</pre>}
    </li>
  );
}
