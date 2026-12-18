import { useEffect, useState } from "react";
import { ApiError, api } from "../lib/api";

type Status = { plan: string; status: string; current_period_end: string | null; payments_enabled: boolean; shopify_public_app: boolean };

export default function BillingPanel() {
  const [status, setStatus] = useState<Status | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const returnedFromCheckout = new URLSearchParams(window.location.search).get("billing") === "success";

  useEffect(() => { api<Status>("/api/billing/status").then(setStatus).catch((reason: unknown) => setError(explain(reason))); }, []);

  async function checkout() {
    setBusy(true); setError("");
    try {
      const result = await api<{ url: string }>("/api/billing/checkout", { method: "POST", headers: { "Idempotency-Key": crypto.randomUUID() } });
      window.location.assign(result.url);
    } catch (reason) { setError(explain(reason)); setBusy(false); }
  }

  async function portal() {
    setBusy(true); setError("");
    try {
      const result = await api<{ url: string }>("/api/billing/portal", { method: "POST" });
      window.location.assign(result.url);
    } catch (reason) { setError(explain(reason)); setBusy(false); }
  }

  return <section className="billing-panel">
    <div className="billing-heading"><div><h2>{status?.shopify_public_app ? "Shopify App Store plan" : "Plan and billing"}</h2><p>{status?.shopify_public_app ? "This App Store version is free." : "Plan access depends on the billing options configured for this app."}</p></div>{status && <span className={`plan-badge ${status.plan}`}>{status.shopify_public_app ? "Free" : status.plan}</span>}</div>
    {returnedFromCheckout && !status?.shopify_public_app && <p className="billing-pending" role="status">Checkout returned. Your plan changes after Stripe confirms them through its webhook.</p>}
    {status?.shopify_public_app ? <p className="billing-disabled">No subscription or usage charges are enabled for ChatPilot's Shopify App Store launch.</p> : status?.payments_enabled ? <div className="billing-actions">{status.plan === "pro" ? <><p>Pro access is active{status.current_period_end ? ` through ${new Date(status.current_period_end).toLocaleDateString()}` : ""}.</p><button className="quiet-button" disabled={busy} onClick={() => void portal()}>{busy ? "Opening…" : "Manage subscription"}</button></> : <><p>Pro includes up to 2,000 AI drafts per month. The proposed price is $19/month and still needs customer validation.</p><button className="primary-button" disabled={busy} onClick={() => void checkout()}>{busy ? "Opening secure checkout…" : "Upgrade to Pro"}</button></>}</div> : <p className="billing-disabled">Paid billing is not enabled for this app.</p>}
    {error && <p className="form-error" role="alert">{error}</p>}
  </section>;
}

function explain(reason: unknown): string {
  return reason instanceof ApiError ? reason.message : "Billing could not be opened. Please try again.";
}
