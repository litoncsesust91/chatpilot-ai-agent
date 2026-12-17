import { useEffect, useState } from "react";
import { ApiError, api } from "../lib/api";

type MeterLine = {
  meter: "ai_draft" | "sms" | "email";
  used_units: number;
  included_units: number;
  billable_units: number;
  unit_price_micros: number;
  charge_micros: number;
};
type MessageGroup = {
  channel: string;
  purpose: string;
  provider: string;
  outcome: string;
  quantity: number;
  provider_cost_micros: number;
};
type BillingPreview = {
  configured: boolean;
  period: string;
  currency: string | null;
  rate_card: { id: string; version: number } | null;
  calculation_id: string | null;
  calculated_at?: string;
  total_micros: number | null;
  provider_cost_micros: number;
  meters: MeterLine[];
  message_groups: MessageGroup[];
  ai_drafts: number;
  message_count: number;
};

function money(micros: number | null, currency: string | null): string {
  if (micros === null || !currency) return "Not calculated";
  return new Intl.NumberFormat(undefined, { style: "currency", currency }).format(micros / 1_000_000);
}

export default function UsageBillingPanel() {
  const [period, setPeriod] = useState(() => new Date().toISOString().slice(0, 7));
  const [data, setData] = useState<BillingPreview | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    let active = true;
    api<BillingPreview>(`/api/usage/billing?period=${encodeURIComponent(period)}`)
      .then((response) => { if (active) { setData(response); setError(""); } })
      .catch((reason: unknown) => {
        if (active) setError(reason instanceof ApiError ? reason.message : "Could not load usage billing.");
      });
    return () => { active = false; };
  }, [period]);

  return <section className="usage-panel">
    <div className="billing-heading"><div><h2>Usage billing</h2><p>Your figures use the same rate card and calculation snapshot shown to the application owner.</p></div><label className="period-picker">Billing month<input type="month" value={period} onChange={(event) => setPeriod(event.target.value)} /></label></div>
    {error && <p className="form-error" role="alert">{error}</p>}
    {data && <>
      <div className="billing-usage-summary">
        <div><span>Calculated usage charge</span><strong>{money(data.total_micros, data.currency)}</strong></div>
        <div><span>Provider cost</span><strong>{money(data.provider_cost_micros, data.currency)}</strong></div>
        <div><span>Rate card</span><strong>{data.rate_card ? `Version ${data.rate_card.version}` : "Not configured"}</strong></div>
        <div><span>Calculation ID</span><strong>{data.calculation_id ?? "Pending rate card"}</strong></div>
      </div>
      {!data.configured && <p className="billing-disabled">Usage is recorded, but no rate card is active for this month. The application owner will see the same status until rates are configured.</p>}
      {data.configured && <div className="usage-table-wrap"><table><thead><tr><th>Usage</th><th>Used</th><th>Included</th><th>Billable</th><th>Rate per unit</th><th>Charge</th></tr></thead><tbody>
        {data.meters.map((item) => <tr key={item.meter}><td>{item.meter.replace("_", " ")}</td><td>{item.used_units}</td><td>{item.included_units}</td><td>{item.billable_units}</td><td>{money(item.unit_price_micros, data.currency)}</td><td>{money(item.charge_micros, data.currency)}</td></tr>)}
      </tbody></table></div>}
      <div className="usage-table-wrap billing-message-groups"><table><thead><tr><th>Channel</th><th>Purpose</th><th>Provider</th><th>Outcome</th><th>Messages</th><th>Provider cost</th></tr></thead><tbody>
        {data.message_groups.length ? data.message_groups.map((item) => <tr key={`${item.channel}:${item.purpose}:${item.provider}:${item.outcome}`}><td>{item.channel}</td><td>{item.purpose.replaceAll("_", " ")}</td><td>{item.provider}</td><td>{item.outcome}</td><td>{item.quantity}</td><td>{money(item.provider_cost_micros, data.currency)}</td></tr>) : <tr><td colSpan={6}>No outbound messages recorded this month.</td></tr>}
      </tbody></table></div>
      <p className="billing-disabled">This is a billing preview. It does not create a charge or invoice. {data.calculated_at ? `Last recalculated ${new Date(data.calculated_at).toLocaleString()}.` : ""}</p>
    </>}
  </section>;
}
