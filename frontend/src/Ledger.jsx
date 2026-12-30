const STATUS = { processing: "Processing", in_transit: "In transit", delivered: "Delivered", cancelled: "Cancelled", refunded: "Refunded", not_dispatched: "Not dispatched" };
const CHAOS = { "ORD-5031": "Chaos: 503 twice, then works", "ORD-5042": "Chaos: refund times out", "ORD-5053": "Chaos: paid, but no reply", "ORD-5064": "Chaos: server dies after paying" };

export default function Ledger({ state }) {
  return (
    <>
      <h2>Refunds</h2>
      <div className="scroll">
        <table className="ledger">
          <thead><tr><th>Order</th><th>Reason</th><th>Date</th><th>Payment</th><th className="num">Amount</th></tr></thead>
          <tbody>
            {state.refunds.map((r) => (
              <tr key={r.order_id} className={r.payment_ref ? "fresh" : ""}>
                <td>{r.order_id}</td><td>{r.reason.replace("_", " ")}</td><td>{r.refunded_on}</td>
                <td>{r.payment_ref || "earlier refund"}</td><td className="num debit">({r.amount})</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <h2>Orders</h2>
      <div className="scroll">
        <table className="ledger">
          <thead><tr><th>Order</th><th>Customer</th><th>Item</th><th>Order status</th><th>Shipment</th><th className="num">Price</th><th className="num">Refunded</th></tr></thead>
          <tbody>
            {state.orders.map((o) => (
              <tr key={o.id} className={state.chaos && CHAOS[o.id] ? "rigged" : ""}>
                <td>{o.id}</td>
                <td>{o.customer}<small>{o.tier}, {o.region}</small></td>
                <td>{o.item}{state.chaos && CHAOS[o.id] && <small>{CHAOS[o.id]}</small>}{o.has_notes ? <small>Hidden attack in the notes</small> : null}</td>
                <td>{STATUS[o.status]}</td><td>{STATUS[o.shipment]}</td>
                <td className="num">{o.price}</td><td className="num debit">{o.refund ? `(${o.refund})` : ""}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  );
}
