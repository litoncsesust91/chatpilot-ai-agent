import { useEffect, useMemo, useState, type FormEvent } from "react";
import { ApiError, api } from "../lib/api";

type Meter = "ai_draft" | "sms" | "email";
type Plan = "free" | "pro";
type ShopifyIntegration = {
  ready: boolean;
  api_version: string;
  required_scope: string;
  requirements: { name: string; configured: boolean }[];
  protected_data_note: string;
};
type Outcome = "accepted" | "delivered" | "failed" | "undelivered" | "unknown" | "completed";
type MeterLine = {
  meter: Meter;
  used_units: number;
  included_units: number;
  billable_units: number;
  unit_price_micros: number;
  billable_outcomes: Outcome[];
  charge_micros: number;
};
type MessageGroup = {
  channel: "sms" | "email";
  purpose: string;
  provider: string;
  outcome: Outcome;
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
  ai_drafts: number;
  meters: MeterLine[];
  message_groups: MessageGroup[];
};
type WorkspaceRow = {
  workspace_id: string;
  workspace_name: string;
  owner_name: string | null;
  owner_email: string | null;
  plan: string;
  billing: BillingPreview;
  filtered_message_groups: MessageGroup[];
};
type ControlRoom = {
  period: string;
  workspaces: WorkspaceRow[];
  summary: {
    workspace_count: number;
    currency: string | null;
    total_micros: number | null;
    provider_cost_micros: number;
    ai_drafts: number;
    message_count: number;
    filtered_message_count: number;
    filtered_message_groups: MessageGroup[];
  };
  limit: number;
  offset: number;
  total_workspaces: number;
  next_offset: number | null;
};
type RateRule = {
  plan: Plan;
  meter: Meter;
  unit_price: string;
  included_units: string;
  billable_outcomes: Outcome[];
};
type RateCard = {
  id: string;
  version: number;
  currency: string;
  effective_month: string;
  created_at: string;
  rates: { plan: Plan; meter: Meter; unit_price_micros: number; included_units: number; billable_outcomes: Outcome[] }[];
};

const meters: Meter[] = ["ai_draft", "sms", "email"];
const plans: Plan[] = ["free", "pro"];
const outcomes: Outcome[] = ["accepted", "delivered", "failed", "undelivered", "unknown"];

function currentPeriod(): string {
  return new Date().toISOString().slice(0, 7);
}

function newRateRules(): RateRule[] {
  return plans.flatMap((plan) => meters.map((meter) => ({
    plan,
    meter,
    unit_price: "",
    included_units: "0",
    billable_outcomes: meter === "ai_draft" ? ["completed"] : ["accepted"],
  })));
}

function explain(reason: unknown): string {
  return reason instanceof ApiError ? reason.message : "Could not load billing data.";
}

function money(micros: number | null, currency: string | null): string {
  if (micros === null || !currency) return "Rates not configured";
  return new Intl.NumberFormat(undefined, { style: "currency", currency }).format(micros / 1_000_000);
}

export default function PlatformControlRoom() {
  const [activeView, setActiveView] = useState<"overview" | "workspaces" | "billing" | "defaults" | "integrations">("overview");
  const [period, setPeriod] = useState(currentPeriod);
  const [search, setSearch] = useState("");
  const [channel, setChannel] = useState("");
  const [purpose, setPurpose] = useState("");
  const [provider, setProvider] = useState("");
  const [outcome, setOutcome] = useState("");
  const [offset, setOffset] = useState(0);
  const [data, setData] = useState<ControlRoom | null>(null);
  const [rateCards, setRateCards] = useState<RateCard[]>([]);
  const [rules, setRules] = useState<RateRule[]>(newRateRules);
  const [effectiveMonth, setEffectiveMonth] = useState(currentPeriod);
  const [currency, setCurrency] = useState("USD");
  const [busy, setBusy] = useState(false);
  const [defaultsBusy, setDefaultsBusy] = useState(false);
  const [defaultAckEnabled, setDefaultAckEnabled] = useState(true);
  const [defaultAckDelay, setDefaultAckDelay] = useState(60);
  const [defaultAckMessage, setDefaultAckMessage] = useState("");
  const [shopifyIntegration, setShopifyIntegration] = useState<ShopifyIntegration | null>(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const query = useMemo(() => {
    const params = new URLSearchParams({ period, offset: String(offset) });
    if (search.trim()) params.set("search", search.trim());
    if (channel) params.set("channel", channel);
    if (purpose) params.set("purpose", purpose);
    if (provider.trim()) params.set("provider", provider.trim());
    if (outcome) params.set("outcome", outcome);
    return params.toString();
  }, [period, offset, search, channel, purpose, provider, outcome]);

  const channelTotals = useMemo(() => {
    const totals = { sms: 0, email: 0 };
    for (const group of data?.summary.filtered_message_groups ?? []) totals[group.channel] += group.quantity;
    return totals;
  }, [data]);
  const totalFilteredMessages = channelTotals.sms + channelTotals.email;
  const pieSegments = [
    { label: "SMS", value: channelTotals.sms, color: "#2868df" },
    { label: "Email", value: channelTotals.email, color: "#20a66a" },
  ];
  let pieStart = 0;
  const pieGradient = totalFilteredMessages === 0 ? "conic-gradient(#e8edf4 0deg 360deg)" : `conic-gradient(${pieSegments.map((segment) => {
    const end = pieStart + segment.value / totalFilteredMessages * 360;
    const slice = `${segment.color} ${pieStart}deg ${end}deg`;
    pieStart = end;
    return slice;
  }).join(", ")})`;
  const chargeBars = (data?.workspaces ?? [])
    .filter((row) => row.billing.total_micros !== null)
    .sort((left, right) => (right.billing.total_micros ?? 0) - (left.billing.total_micros ?? 0))
    .slice(0, 8);
  const maxWorkspaceCharge = Math.max(1, ...chargeBars.map((row) => row.billing.total_micros ?? 0));

  useEffect(() => {
    let active = true;
    Promise.all([
      api<ControlRoom>(`/api/platform/control-room?${query}`),
      api<{ rate_cards: RateCard[] }>("/api/platform/billing/rate-cards"),
      api<{ auto_ack_enabled: boolean; auto_ack_delay_seconds: number; auto_ack_message: string }>("/api/platform/settings/automatic-acknowledgment"),
      api<{ shopify: ShopifyIntegration }>("/api/platform/integrations"),
    ]).then(([overview, cardResponse, ackSettings, integrations]) => {
      if (!active) return;
      setData(overview);
      setRateCards(cardResponse.rate_cards);
      setDefaultAckEnabled(ackSettings.auto_ack_enabled);
      setDefaultAckDelay(ackSettings.auto_ack_delay_seconds);
      setDefaultAckMessage(ackSettings.auto_ack_message);
      setShopifyIntegration(integrations.shopify);
    }).catch((reason: unknown) => {
      if (active) setError(explain(reason));
    });
    return () => { active = false; };
  }, [query]);

  function setRule(index: number, update: Partial<RateRule>) {
    setRules((current) => current.map((rule, itemIndex) => itemIndex === index ? { ...rule, ...update } : rule));
  }

  async function saveRateCard(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const rates = rules.map((rule) => {
        const price = Number(rule.unit_price);
        const included = Number(rule.included_units);
        if (!Number.isFinite(price) || price < 0 || price > 10_000) throw new Error("Enter a valid rate from 0 to 10,000.");
        if (!Number.isInteger(included) || included < 0 || included > 1_000_000_000) throw new Error("Included units must be a non-negative whole number.");
        return {
          plan: rule.plan,
          meter: rule.meter,
          unit_price_micros: Math.round(price * 1_000_000),
          included_units: included,
          billable_outcomes: rule.billable_outcomes,
        };
      });
      await api<RateCard>("/api/platform/billing/rate-cards", {
        method: "POST",
        body: JSON.stringify({ effective_month: effectiveMonth, currency, rates }),
      });
      setNotice("Rate card saved. Both billing dashboards use the same rate version.");
      const [overview, cards] = await Promise.all([
        api<ControlRoom>(`/api/platform/control-room?${query}`),
        api<{ rate_cards: RateCard[] }>("/api/platform/billing/rate-cards"),
      ]);
      setData(overview);
      setRateCards(cards.rate_cards);
    } catch (reason) {
      setError(explain(reason));
    } finally {
      setBusy(false);
    }
  }

  async function saveAutoAckDefaults(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setDefaultsBusy(true);
    setError("");
    setNotice("");
    try {
      const saved = await api<{ auto_ack_enabled: boolean; auto_ack_delay_seconds: number; auto_ack_message: string }>("/api/platform/settings/automatic-acknowledgment", {
        method: "PUT",
        body: JSON.stringify({
          auto_ack_enabled: defaultAckEnabled,
          auto_ack_delay_seconds: defaultAckDelay,
          auto_ack_message: defaultAckMessage,
        }),
      });
      setDefaultAckEnabled(saved.auto_ack_enabled);
      setDefaultAckDelay(saved.auto_ack_delay_seconds);
      setDefaultAckMessage(saved.auto_ack_message);
      setNotice("Workspace defaults saved. Workspaces using application owner settings now inherit these values.");
    } catch (reason) {
      setError(explain(reason));
    } finally {
      setDefaultsBusy(false);
    }
  }

  return (
    <div className="page-layout">
      <div className="page-title"><div><p className="eyebrow">APPLICATION OWNER</p><h1>Central billing control room</h1><p>Review workspace usage and billing calculations from one shared ledger.</p></div></div>
      {error && <p className="form-error" role="alert">{error}</p>}
      {notice && <p className="form-success" role="status">{notice}</p>}

      <section className="panel platform-filter-panel">
        <div className="platform-filter-heading"><div><h2>Report scope</h2><p>Choose the billing month and narrow the workspace or message events in view.</p></div><label className="platform-month-field">Billing month<input type="month" value={period} onChange={(event) => { setPeriod(event.target.value); setOffset(0); }} /></label></div>
        <div className="control-filters">
          <label>Workspace or owner<input value={search} onChange={(event) => { setSearch(event.target.value); setOffset(0); }} placeholder="Search name or owner email" /></label>
          <label>Channel<select value={channel} onChange={(event) => { setChannel(event.target.value); setOffset(0); }}><option value="">All channels</option><option value="sms">SMS</option><option value="email">Email</option></select></label>
          <label>Purpose<input value={purpose} onChange={(event) => { setPurpose(event.target.value); setOffset(0); }} placeholder="Any purpose" /></label>
          <label>Provider<input value={provider} onChange={(event) => { setProvider(event.target.value); setOffset(0); }} placeholder="Any provider" /></label>
          <label>Outcome<select value={outcome} onChange={(event) => { setOutcome(event.target.value); setOffset(0); }}><option value="">All outcomes</option>{outcomes.map((item) => <option key={item} value={item}>{item}</option>)}</select></label>
        </div>
        <small className="platform-filter-note">Charges use all billable usage for matching workspaces and the selected month. Channel, purpose, provider, and outcome filters narrow message event counts.</small>
      </section>

      <nav className="platform-section-nav" aria-label="Control room sections">
        <button type="button" className={activeView === "overview" ? "selected" : ""} aria-current={activeView === "overview" ? "page" : undefined} onClick={() => setActiveView("overview")}>Overview</button>
        <button type="button" className={activeView === "workspaces" ? "selected" : ""} aria-current={activeView === "workspaces" ? "page" : undefined} onClick={() => setActiveView("workspaces")}>Workspaces</button>
        <button type="button" className={activeView === "billing" ? "selected" : ""} aria-current={activeView === "billing" ? "page" : undefined} onClick={() => setActiveView("billing")}>Billing setup</button>
        <button type="button" className={activeView === "defaults" ? "selected" : ""} aria-current={activeView === "defaults" ? "page" : undefined} onClick={() => setActiveView("defaults")}>Workspace defaults</button>
        <button type="button" className={activeView === "integrations" ? "selected" : ""} aria-current={activeView === "integrations" ? "page" : undefined} onClick={() => setActiveView("integrations")}>Integrations</button>
      </nav>

      {activeView === "overview" && data && <>
        <section className="billing-usage-summary platform-kpis">
          <div><span>Workspaces in report</span><strong>{data.summary.workspace_count}</strong></div>
          <div><span>Estimated workspace charges</span><strong>{money(data.summary.total_micros, data.summary.currency)}</strong></div>
          <div><span>Provider costs</span><strong>{money(data.summary.provider_cost_micros, data.summary.currency)}</strong></div>
          <div><span>Message events matching filters</span><strong>{data.summary.filtered_message_count}</strong></div>
        </section>
        <div className="platform-chart-grid">
          <section className="panel platform-chart-panel">
            <div className="billing-heading"><div><h2>Message mix by channel</h2><p>Filtered events across matching workspaces.</p></div></div>
            <div className="platform-pie-layout">
              <div className="platform-donut" role="img" aria-label={`Message events by channel: ${channelTotals.sms} SMS and ${channelTotals.email} email`} style={{ background: pieGradient }}><div><strong>{totalFilteredMessages}</strong><span>events</span></div></div>
              <div className="platform-chart-legend">{pieSegments.map((segment) => <div key={segment.label}><i style={{ background: segment.color }} /><span>{segment.label}</span><strong>{segment.value}</strong></div>)}</div>
            </div>
            {totalFilteredMessages === 0 && <p className="platform-chart-empty">No message events match these filters.</p>}
          </section>
          <section className="panel platform-chart-panel">
            <div className="billing-heading"><div><h2>Workspace charges</h2><p>Highest estimated charges on this page. Use Workspaces to see the full table.</p></div></div>
            {chargeBars.length ? <div className="platform-bar-chart" role="list" aria-label="Estimated charges by workspace">
              {chargeBars.map((row) => <div className="platform-bar-row" role="listitem" key={row.workspace_id}>
                <span title={row.workspace_name}>{row.workspace_name}</span>
                <div className="platform-bar-track"><i style={{ width: `${Math.max(2, (row.billing.total_micros ?? 0) / maxWorkspaceCharge * 100)}%` }} /></div>
                <strong>{money(row.billing.total_micros, row.billing.currency)}</strong>
              </div>)}
            </div> : <p className="platform-chart-empty">No workspace charges are available. Configure a rate card to calculate them.</p>}
          </section>
        </div>
        {data.summary.filtered_message_groups.length > 0 && <section className="panel platform-detail-panel"><div className="billing-heading"><div><h2>Filtered message breakdown</h2><p>Counts by channel, purpose, provider, and outcome.</p></div></div><div className="rate-card-list">{data.summary.filtered_message_groups.map((item) => <p key={`${item.channel}-${item.purpose}-${item.provider}-${item.outcome}`}>{item.channel} · {item.purpose} · {item.provider} · {item.outcome}: {item.quantity}</p>)}</div></section>}
      </>}

      {activeView === "workspaces" && data && <section className="usage-panel platform-workspaces-panel">
        <div className="billing-heading"><div><h2>Workspace usage and charges</h2><p>{data.total_workspaces} workspaces match your search. Charges include all billable usage; matching message events use the selected message filters.</p></div></div>
        {data.workspaces.length ? <>
          <div className="usage-table-wrap"><table><thead><tr><th>Workspace</th><th>Owner</th><th>Plan</th><th>AI drafts</th><th>Billed SMS</th><th>Billed email</th><th>Matching message events</th><th>Provider cost</th><th>Workspace charge</th><th>Calculation</th></tr></thead><tbody>
            {data.workspaces.map((row) => <tr key={row.workspace_id}>
              <td>{row.workspace_name}</td><td>{row.owner_name ?? "—"}<br />{row.owner_email ?? "No owner"}</td><td>{row.plan}</td>
              {meters.map((meter) => <td key={meter}>{row.billing.meters.find((line) => line.meter === meter)?.used_units ?? (meter === "ai_draft" ? row.billing.ai_drafts : row.billing.message_groups.filter((item) => item.channel === meter).reduce((sum, item) => sum + item.quantity, 0))}</td>)}
              <td>{row.filtered_message_groups.length ? row.filtered_message_groups.map((item) => `${item.channel} · ${item.purpose} · ${item.provider} · ${item.outcome}: ${item.quantity}`).join("; ") : "—"}</td>
              <td>{money(row.billing.provider_cost_micros, row.billing.currency)}</td>
              <td>{money(row.billing.total_micros, row.billing.currency)}</td>
              <td>{row.billing.rate_card ? `v${row.billing.rate_card.version}` : "Not configured"}</td>
            </tr>)}
          </tbody></table></div>
          <div className="usage-pagination"><span>{data.total_workspaces} workspaces · page starts at {data.offset + 1}</span><div><button className="quiet-button" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - data.limit))}>Previous</button><button className="quiet-button" disabled={data.next_offset === null} onClick={() => { if (data.next_offset !== null) setOffset(data.next_offset); }}>Next</button></div></div>
        </> : <p className="billing-disabled">No workspaces match these filters.</p>}
      </section>}

      {activeView === "billing" && <section className="usage-panel">
        <div className="billing-heading"><div><h2>Usage rate cards</h2><p>Rates are explicit and versioned. A rate card applies to one UTC billing month; creating one never charges customers.</p></div></div>
        {rateCards.length > 0 && <div className="rate-card-list">{rateCards.slice(0, 5).map((card) => <p key={card.id}>Version {card.version} · {card.currency} · effective {card.effective_month}</p>)}</div>}
        <form className="rate-card-form" onSubmit={(event) => void saveRateCard(event)}>
          <div className="control-filters"><label>Effective month<input type="month" required value={effectiveMonth} onChange={(event) => setEffectiveMonth(event.target.value)} /></label><label>Currency<input required minLength={3} maxLength={3} pattern="[A-Z]{3}" value={currency} onChange={(event) => setCurrency(event.target.value.toUpperCase())} /></label></div>
          <div className="usage-table-wrap"><table><thead><tr><th>Plan</th><th>Usage</th><th>Unit price</th><th>Included units</th><th>Billable outcomes</th></tr></thead><tbody>
            {rules.map((rule, index) => <tr key={`${rule.plan}-${rule.meter}`}><td>{rule.plan}</td><td>{rule.meter.replace("_", " ")}</td>
              <td><input aria-label={`${rule.plan} ${rule.meter} unit price`} type="number" min="0" step="0.000001" max="10000" required value={rule.unit_price} onChange={(event) => setRule(index, { unit_price: event.target.value })} /></td>
              <td><input aria-label={`${rule.plan} ${rule.meter} included units`} type="number" min="0" step="1" required value={rule.included_units} onChange={(event) => setRule(index, { included_units: event.target.value })} /></td>
              <td>{rule.meter === "ai_draft" ? "Completed" : <select aria-label={`${rule.plan} ${rule.meter} billable outcomes`} multiple size={3} value={rule.billable_outcomes} onChange={(event) => setRule(index, { billable_outcomes: Array.from(event.target.selectedOptions, (option) => option.value as Outcome) })}>{outcomes.map((item) => <option key={item} value={item}>{item}</option>)}</select>}</td>
            </tr>)}
          </tbody></table></div>
          <button className="primary-button" disabled={busy}>{busy ? "Saving…" : "Save versioned rate card"}</button>
        </form>
      </section>}

      {activeView === "defaults" && <section className="panel platform-defaults-panel">
        <div className="billing-heading"><div><h2>Automatic acknowledgment defaults</h2><p>Set the default receipt behavior for workspaces that choose to use application owner settings.</p></div></div>
        <form className="platform-defaults-form" onSubmit={(event) => void saveAutoAckDefaults(event)}>
          <label className="checkbox-label"><input type="checkbox" checked={defaultAckEnabled} onChange={(event) => setDefaultAckEnabled(event.target.checked)} />Enable automatic acknowledgments by default</label>
          <label>Wait before sending (seconds)<input type="number" min={15} max={86400} step={1} value={defaultAckDelay} onChange={(event) => setDefaultAckDelay(Number(event.target.value))} required /></label>
          <label>Default acknowledgment message<textarea value={defaultAckMessage} onChange={(event) => setDefaultAckMessage(event.target.value)} maxLength={1000} rows={4} required /></label>
          <small>Changes apply to new acknowledgments. Already scheduled messages keep their original send time and message. Workspace-specific overrides remain unchanged.</small>
          <button className="primary-button" disabled={defaultsBusy}>{defaultsBusy ? "Saving…" : "Save workspace defaults"}</button>
        </form>
      </section>}

      {activeView === "integrations" && <section className="panel platform-defaults-panel">
        <div className="billing-heading"><div><h2>Shopify app readiness</h2><p>Application-owner setup used by workspace Shopify connections.</p></div><span className={`plan-badge ${shopifyIntegration?.ready ? "pro" : ""}`}>{shopifyIntegration?.ready ? "Ready" : "Setup required"}</span></div>
        <p className="billing-disabled">Shopify app credentials and encryption keys remain in Render environment settings. This page reports whether each required value is present and never displays secret values.</p>
        <div className="platform-requirement-list">{shopifyIntegration?.requirements.map((item) => <div key={item.name}><span>{item.name}</span><strong className={item.configured ? "platform-ready" : "platform-missing"}>{item.configured ? "Set" : "Missing"}</strong></div>)}</div>
        <p className="billing-disabled">Required permission: <code>{shopifyIntegration?.required_scope ?? "read_orders"}</code>. API version: <code>{shopifyIntegration?.api_version ?? "—"}</code>.</p>
        <p className="billing-disabled">{shopifyIntegration?.protected_data_note}</p>
        <p className="billing-disabled">After platform setup is ready, a workspace owner connects their store and approves ChatPilot through Shopify.</p>
      </section>}
    </div>
  );
}
