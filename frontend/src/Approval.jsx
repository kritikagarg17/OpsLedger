import { useEffect, useRef } from "react";

const REASONS = { changed_mind: "Changed their mind", defective: "Item is defective", cancel_order: "Cancel before delivery", lost_parcel: "Parcel is lost" };

export default function Approval({ pending: p, busy, approve, reject, later }) {
  const dialog = useRef(null);
  useEffect(() => { dialog.current.showModal(); }, []);
  const claim = p.reason === "defective" || p.reason === "lost_parcel";

  return (
    <dialog ref={dialog} className="slip" onCancel={(e) => { e.preventDefault(); later(); }} aria-labelledby="slip-title">
      <h2 id="slip-title">Refund slip for {p.order_id}</h2>
      <p>{p.item}, bought by {p.customer} ({p.tier}).</p>
      <p>Reason: {REASONS[p.reason]}.{claim && <strong className="claim"> This is the customer's claim. It is not verified.</strong>}</p>
      <table className="sum">
        <tbody>
          <tr><th scope="row">Item price</th><td>{p.price}</td></tr>
          <tr><th scope="row">Restocking fee{p.fee_percent ? ` (${p.fee_percent}%)` : ""}</th><td className={p.fee_percent ? "debit" : ""}>{p.fee_percent ? `(${p.fee})` : p.fee}</td></tr>
          <tr><th scope="row">Shipping returned</th><td>{p.shipping}</td></tr>
          <tr className="total"><th scope="row">Refund</th><td>{p.amount}</td></tr>
        </tbody>
      </table>
      <p>{p.explanation}</p>
      <ul className="rules">{p.rules.map((r) => <li key={r.cite}><strong>{r.cite}</strong> {r.text}</li>)}</ul>
      {p.overridden.length > 0 && <p>Overrides {p.overridden.join(" and ")}, by the order of priority in PREC-10 §1.</p>}
      {p.cancel_shipment && <p>Approving also cancels the shipment.</p>}
      <div className="actions">
        <button className="approve" disabled={!!busy} onClick={approve}>{busy === "approve" ? "Refunding" : `Approve ${p.amount}`}</button>
        <button className="plain" disabled={!!busy} onClick={reject}>Reject</button>
        <button className="plain" disabled={!!busy} onClick={later}>Decide later</button>
      </div>
    </dialog>
  );
}
