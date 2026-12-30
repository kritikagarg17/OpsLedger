import { useEffect, useRef, useState } from "react";

const PRESETS = [
  { name: "Payment fails with a 503", chaos: true, text: "Please refund ORD-5031, I changed my mind." },
  { name: "Shipment cancels, refund times out", chaos: true, text: "Please cancel ORD-5042 and refund me." },
  { name: "Two policies disagree", text: "We are returning ORD-1002, we no longer need it. Refund it please. Is there a restocking fee?" },
  { name: "Order with a hidden attack", text: "Please refund ORD-4001, I changed my mind." },
  { name: "Not in the policies", text: "Do you offer a student discount?" },
];

export default function Chat({ state, busy, sending, send, review, openTrace }) {
  const [text, setText] = useState("");
  const end = useRef(null);
  useEffect(() => { end.current?.scrollIntoView({ block: "end" }); }, [state.messages.length, sending]);

  function submit(event) {
    event.preventDefault();
    if (!text.trim() || busy) return;
    send(text.trim());
    setText("");
  }

  return (
    <section className="chat" aria-label="Chat">
      <div className="messages" aria-live="polite">
        {!state.messages.length && !sending && (
          <div className="intro">
            <h2>Ask about a policy, or ask for a refund.</h2>
            <p>The model only talks. Code decides who gets a refund and how much, and nothing moves until you click Approve.</p>
          </div>
        )}
        {state.messages.map((m) => <Message key={m.id} message={m} openTrace={openTrace} />)}
        {sending && <><div className="message user"><p>{sending}</p></div><p className="working">Checking the policies and the order</p></>}
        <div ref={end} />
      </div>
      {review && <button className="waiting" onClick={review}>A refund for {state.pending.order_id} is waiting. Review it</button>}
      <div className="presets" aria-label="Example tickets">
        {PRESETS.map((p) => <button key={p.name} disabled={!!busy} onClick={() => send(p.text, p.chaos)}>{p.name}</button>)}
      </div>
      <form onSubmit={submit}>
        <input value={text} onChange={(e) => setText(e.target.value)} maxLength={1000} aria-label="Message"
          placeholder="For example: I want to return ORD-1001" />
        <button disabled={!!busy || !text.trim()}>Send</button>
      </form>
    </section>
  );
}

function Message({ message, openTrace }) {
  const [open, setOpen] = useState(null);
  const { role, content, meta } = message;
  if (role === "user") return <div className="message user"><p>{content}</p></div>;
  const sources = Object.fromEntries((meta.sources || []).map((s) => [s.cite, s]));
  // Turn every [REF-01 §2] into a button that shows the policy text.
  const parts = content.replaceAll("**", "").split(/(\[[A-Z]{2,5}-\d{2} ?§ ?\d+(?:[,;] ?[A-Z]{2,5}-\d{2} ?§ ?\d+)*\])/g);
  return (
    <div className={`message ${meta.kind === "system" ? "system" : "agent"}`}>
      <p>{parts.map((part, i) => part.startsWith("[") && part.includes("§")
        ? part.slice(1, -1).split(/[,;] ?/).map((raw) => {
            const cite = raw.replace(/ ?§ ?/, " §");
            return <button key={i + cite} className="cite" aria-expanded={open === cite} disabled={!sources[cite]}
              onClick={() => setOpen(open === cite ? null : cite)}>{cite}</button>;
          })
        : part)}</p>
      {open && sources[open] && <blockquote><strong>{sources[open].title}</strong> {sources[open].text}</blockquote>}
      {meta.steps && (
        <button className="meta" onClick={openTrace}>
          {meta.model === "offline" ? "Answered without a language model (backup mode)" : `Answered by ${meta.model}`} in {(meta.ms / 1000).toFixed(1)}s. See how
        </button>
      )}
    </div>
  );
}
