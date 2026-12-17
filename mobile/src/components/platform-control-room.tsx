import { useEffect, useMemo, useState } from "react";
import { ActivityIndicator, Pressable, ScrollView, StyleSheet, Switch, Text, TextInput, View } from "react-native";
import Svg, { Circle, Path } from "react-native-svg";
import { router } from "expo-router";
import { ApiError } from "../lib/api";
import { colors } from "../lib/theme";
import { useAuth } from "../providers/auth-provider";
import { Card, InlineError, Page, PrimaryButton } from "./ui";

type Meter = "ai_draft" | "sms" | "email";
type Outcome = "accepted" | "delivered" | "failed" | "undelivered" | "unknown" | "completed";
type MessageGroup = { channel: "sms" | "email"; purpose: string; provider: string; outcome: Outcome; quantity: number; provider_cost_micros: number };
type MeterLine = { meter: Meter; used_units: number; included_units: number; billable_units: number; unit_price_micros: number; billable_outcomes: Outcome[]; charge_micros: number };
type BillingPreview = { configured: boolean; currency: string | null; total_micros: number | null; provider_cost_micros: number; ai_drafts: number; rate_card: { id: string; version: number } | null; meters: MeterLine[]; message_groups: MessageGroup[] };
type WorkspaceRow = { workspace_id: string; workspace_name: string; owner_name: string | null; owner_email: string | null; plan: string; billing: BillingPreview; filtered_message_groups: MessageGroup[] };
type Report = {
  summary: { workspace_count: number; currency: string | null; total_micros: number | null; provider_cost_micros: number; filtered_message_count: number; filtered_message_groups: MessageGroup[] };
  workspaces: WorkspaceRow[];
  limit: number;
  offset: number;
  total_workspaces: number;
  next_offset: number | null;
};
type RateInput = { plan: "free" | "pro"; meter: Meter; unit_price: string; included_units: string; billable_outcomes: Outcome[] };
type RateCard = { id: string; version: number; currency: string; effective_month: string };
type AutoAckDefaults = { auto_ack_enabled: boolean; auto_ack_delay_seconds: number; auto_ack_message: string };
type ShopifyIntegration = { ready: boolean; api_version: string; required_scope: string; requirements: { name: string; configured: boolean }[]; protected_data_note: string };
type Section = "overview" | "workspaces" | "billing" | "defaults" | "integrations";

const outcomes: Outcome[] = ["accepted", "delivered", "failed", "undelivered", "unknown"];
const meters: Meter[] = ["ai_draft", "sms", "email"];
const sections: { id: Section; title: string }[] = [
  { id: "overview", title: "Overview" },
  { id: "workspaces", title: "Workspaces" },
  { id: "billing", title: "Billing setup" },
  { id: "defaults", title: "Workspace defaults" },
  { id: "integrations", title: "Integrations" },
];

function monthNow() { return new Date().toISOString().slice(0, 7); }
function errorMessage(error: unknown) { return error instanceof ApiError ? error.message : "Could not load control-room data."; }
function money(micros: number | null, currency: string | null) {
  if (micros === null || !currency) return "Rates not configured";
  try { return new Intl.NumberFormat(undefined, { style: "currency", currency }).format(micros / 1_000_000); }
  catch { return `${currency} ${(micros / 1_000_000).toFixed(2)}`; }
}
function newRules(): RateInput[] {
  return (["free", "pro"] as const).flatMap((plan) => meters.map((meter): RateInput => ({
    plan, meter, unit_price: "", included_units: "0", billable_outcomes: meter === "ai_draft" ? ["completed"] : ["accepted"],
  })));
}
function piePath(start: number, end: number): string {
  const cx = 50; const cy = 50; const radius = 47;
  const point = (angle: number) => {
    const radians = (angle - 90) * Math.PI / 180;
    return `${(cx + radius * Math.cos(radians)).toFixed(3)} ${(cy + radius * Math.sin(radians)).toFixed(3)}`;
  };
  const sweep = end - start;
  return `M ${cx} ${cy} L ${point(start)} A ${radius} ${radius} 0 ${sweep > 180 ? 1 : 0} 1 ${point(end)} Z`;
}

export default function PlatformControlRoomScreen() {
  const { request } = useAuth();
  const [authorized, setAuthorized] = useState<boolean | null>(null);
  const [activeSection, setActiveSection] = useState<Section>("overview");
  const [report, setReport] = useState<Report | null>(null);
  const [rateCards, setRateCards] = useState<RateCard[]>([]);
  const [defaults, setDefaults] = useState<AutoAckDefaults>({ auto_ack_enabled: true, auto_ack_delay_seconds: 60, auto_ack_message: "" });
  const [shopify, setShopify] = useState<ShopifyIntegration | null>(null);
  const [rules, setRules] = useState<RateInput[]>(newRules);
  const [period, setPeriod] = useState(monthNow);
  const [searchDraft, setSearchDraft] = useState("");
  const [channelDraft, setChannelDraft] = useState("");
  const [purposeDraft, setPurposeDraft] = useState("");
  const [providerDraft, setProviderDraft] = useState("");
  const [outcomeDraft, setOutcomeDraft] = useState("");
  const [filter, setFilter] = useState({ period: monthNow(), search: "", channel: "", purpose: "", provider: "", outcome: "" });
  const [offset, setOffset] = useState(0);
  const [effectiveMonth, setEffectiveMonth] = useState(monthNow);
  const [currency, setCurrency] = useState("USD");
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const query = useMemo(() => {
    const params = new URLSearchParams({ period: filter.period, offset: String(offset) });
    if (filter.search) params.set("search", filter.search);
    if (filter.channel) params.set("channel", filter.channel);
    if (filter.purpose) params.set("purpose", filter.purpose);
    if (filter.provider) params.set("provider", filter.provider);
    if (filter.outcome) params.set("outcome", filter.outcome);
    return params.toString();
  }, [filter, offset]);

  useEffect(() => {
    let active = true;
    void (async () => {
      try {
        await request("/api/platform/session");
        if (active) setAuthorized(true);
        const [nextReport, cards, nextDefaults, integrations] = await Promise.all([
          request<Report>(`/api/platform/control-room?${query}`),
          request<{ rate_cards: RateCard[] }>("/api/platform/billing/rate-cards"),
          request<AutoAckDefaults>("/api/platform/settings/automatic-acknowledgment"),
          request<{ shopify: ShopifyIntegration }>("/api/platform/integrations"),
        ]);
        if (!active) return;
        setReport(nextReport);
        setRateCards(cards.rate_cards);
        setDefaults(nextDefaults);
        setShopify(integrations.shopify);
        setError("");
      } catch (reason) {
        if (!active) return;
        if (reason instanceof ApiError && (reason.status === 401 || reason.status === 403)) setAuthorized(false);
        setError(errorMessage(reason));
      } finally { if (active) setLoading(false); }
    })();
    return () => { active = false; };
  }, [query, request]);

  const channelTotals = useMemo(() => {
    const totals = { sms: 0, email: 0 };
    for (const group of report?.summary.filtered_message_groups ?? []) totals[group.channel] += group.quantity;
    return totals;
  }, [report]);
  const messageTotal = channelTotals.sms + channelTotals.email;
  const pies = [
    { name: "SMS", amount: channelTotals.sms, color: "#2868df" },
    { name: "Email", amount: channelTotals.email, color: "#20a66a" },
  ];
  let startAngle = 0;
  const chargeRows = (report?.workspaces ?? []).filter((row) => row.billing.total_micros !== null)
    .sort((a, b) => (b.billing.total_micros ?? 0) - (a.billing.total_micros ?? 0)).slice(0, 8);
  const maxCharge = Math.max(1, ...chargeRows.map((row) => row.billing.total_micros ?? 0));

  async function saveDefaults() {
    setBusy(true); setError(""); setNotice("");
    try {
      const next = await request<AutoAckDefaults>("/api/platform/settings/automatic-acknowledgment", { method: "PUT", body: JSON.stringify(defaults) });
      setDefaults(next); setNotice("Workspace defaults saved. Workspaces that inherit application-owner settings now use these values.");
    } catch (reason) { setError(errorMessage(reason)); }
    finally { setBusy(false); }
  }

  async function saveRates() {
    setBusy(true); setError(""); setNotice("");
    try {
      const rates = rules.map((rule) => {
        const price = Number(rule.unit_price); const included = Number(rule.included_units);
        if (!Number.isFinite(price) || price < 0 || price > 10_000) throw new Error("Enter a valid unit price from 0 to 10,000.");
        if (!Number.isInteger(included) || included < 0 || included > 1_000_000_000) throw new Error("Included units must be a non-negative whole number.");
        return { plan: rule.plan, meter: rule.meter, unit_price_micros: Math.round(price * 1_000_000), included_units: included, billable_outcomes: rule.billable_outcomes };
      });
      const card = await request<RateCard>("/api/platform/billing/rate-cards", { method: "POST", body: JSON.stringify({ effective_month: effectiveMonth, currency, rates }) });
      setRateCards((current) => [card, ...current]);
      setNotice("Rate card saved. Both dashboards use the same versioned rate card.");
    } catch (reason) { setError(errorMessage(reason)); }
    finally { setBusy(false); }
  }

  function updateRule(index: number, patch: Partial<RateInput>) {
    setRules((current) => current.map((rule, item) => item === index ? { ...rule, ...patch } : rule));
  }

  function applyFilters() {
    setOffset(0);
    setFilter({ period, search: searchDraft.trim(), channel: channelDraft, purpose: purposeDraft.trim(), provider: providerDraft.trim(), outcome: outcomeDraft });
  }

  if (loading && !report && authorized !== false) return <Page><Pressable onPress={() => router.replace("/(tabs)/dashboard")}><Text style={styles.backLink}>‹ Workspace</Text></Pressable><View style={styles.center}><ActivityIndicator color={colors.primary} /><Text style={styles.secondary}>Loading control room…</Text></View></Page>;
  if (authorized === false) return <Page><Pressable onPress={() => router.replace("/(tabs)/dashboard")}><Text style={styles.backLink}>‹ Workspace</Text></Pressable><Card><Text style={styles.title}>Application-owner access required</Text><Text style={styles.secondary}>This control room is available only to an account configured as a ChatPilot application owner.</Text>{error ? <InlineError>{error}</InlineError> : null}</Card></Page>;

  return (
    <Page>
      <Pressable onPress={() => router.replace("/(tabs)/dashboard")}><Text style={styles.backLink}>‹ Workspace</Text></Pressable>
      <ScrollView contentContainerStyle={styles.content} keyboardShouldPersistTaps="handled">
        <View><Text style={styles.eyebrow}>APPLICATION OWNER</Text><Text style={styles.title}>Control room</Text><Text style={styles.secondary}>Usage, billing, workspace defaults, and integration readiness.</Text></View>
        {error ? <InlineError>{error}</InlineError> : null}
        {notice ? <Text accessibilityRole="status" style={styles.notice}>{notice}</Text> : null}
        <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={styles.menu}>
          {sections.map((section) => <Pressable key={section.id} accessibilityRole="tab" accessibilityState={{ selected: activeSection === section.id }} onPress={() => setActiveSection(section.id)} style={[styles.menuItem, activeSection === section.id && styles.menuItemSelected]}><Text style={[styles.menuText, activeSection === section.id && styles.menuTextSelected]}>{section.title}</Text></Pressable>)}
        </ScrollView>
        {(activeSection === "overview" || activeSection === "workspaces") && <Card>
          <Text style={styles.cardTitle}>Report scope</Text>
          <Text style={styles.secondary}>Charges cover all billable usage for matching workspaces. Message filters narrow the message counts.</Text>
          <Text style={styles.fieldLabel}>Billing month</Text><TextInput accessibilityLabel="Billing month" value={period} onChangeText={setPeriod} maxLength={7} keyboardType="numbers-and-punctuation" style={styles.input} />
          <Text style={styles.fieldLabel}>Workspace or owner</Text><TextInput accessibilityLabel="Workspace or owner" value={searchDraft} onChangeText={setSearchDraft} placeholder="Workspace title or owner email" style={styles.input} />
          <Text style={styles.fieldLabel}>Message channel</Text><View style={styles.chips}>{["", "sms", "email"].map((item) => <Choice key={item || "all"} label={item || "All"} selected={channelDraft === item} onPress={() => setChannelDraft(item)} />)}</View>
          <Text style={styles.fieldLabel}>Purpose</Text><TextInput accessibilityLabel="Purpose filter" value={purposeDraft} onChangeText={setPurposeDraft} placeholder="Any purpose" style={styles.input} />
          <Text style={styles.fieldLabel}>Provider</Text><TextInput accessibilityLabel="Provider filter" value={providerDraft} onChangeText={setProviderDraft} placeholder="Any provider" style={styles.input} />
          <Text style={styles.fieldLabel}>Outcome</Text><View style={styles.chips}>{["", ...outcomes.filter((item) => item !== "completed")].map((item) => <Choice key={item || "all"} label={item || "All"} selected={outcomeDraft === item} onPress={() => setOutcomeDraft(item)} />)}</View>
          <PrimaryButton label="Apply filters" onPress={applyFilters} />
        </Card>}

        {report && activeSection === "overview" && <>
          <View style={styles.summaryGrid}>
            <Metric title="Workspaces" value={String(report.summary.workspace_count)} />
            <Metric title="Estimated charges" value={money(report.summary.total_micros, report.summary.currency)} />
            <Metric title="Provider costs" value={money(report.summary.provider_cost_micros, report.summary.currency)} />
            <Metric title="Filtered message events" value={String(report.summary.filtered_message_count)} />
          </View>
          <Card>
            <Text style={styles.cardTitle}>Message mix by channel</Text><Text style={styles.secondary}>Filtered events across matching workspaces.</Text>
            <View style={styles.pieLayout}>
              <View style={styles.pieWrap}>
                <Svg width={164} height={164} viewBox="0 0 100 100" accessibilityLabel={`Filtered events: ${channelTotals.sms} SMS and ${channelTotals.email} email`}>
                  {messageTotal === 0 ? <Circle cx="50" cy="50" r="47" fill="#e8edf4" /> : pies.map((part) => {
                    if (!part.amount) return null;
                    const nextAngle = startAngle + part.amount / messageTotal * 360;
                    const shape = nextAngle - startAngle > 359.99
                      ? <Circle key={part.name} cx="50" cy="50" r="47" fill={part.color} />
                      : <Path key={part.name} d={piePath(startAngle, nextAngle)} fill={part.color} stroke="white" strokeWidth="1" />;
                    startAngle = nextAngle;
                    return shape;
                  })}
                </Svg>
                <View pointerEvents="none" style={styles.pieCenter}><Text style={styles.pieTotal}>{messageTotal}</Text><Text style={styles.pieLabel}>events</Text></View>
              </View>
              <View style={styles.legend}>{pies.map((part) => <View key={part.name} style={styles.legendRow}><View style={[styles.legendDot, { backgroundColor: part.color }]} /><Text style={styles.secondary}>{part.name}</Text><Text style={styles.metricValue}>{part.amount}</Text></View>)}</View>
            </View>
            {messageTotal === 0 && <Text style={styles.secondary}>No message events match these filters.</Text>}
          </Card>
          <Card>
            <Text style={styles.cardTitle}>Workspace charges</Text><Text style={styles.secondary}>Highest estimated charges on this page.</Text>
            {chargeRows.length ? chargeRows.map((row) => <View key={row.workspace_id} style={styles.barRow}>
              <Text numberOfLines={1} style={styles.barName}>{row.workspace_name}</Text><View style={styles.barTrack}><View style={[styles.barFill, { width: `${Math.max(2, (row.billing.total_micros ?? 0) / maxCharge * 100)}%` }]} /></View><Text style={styles.barValue}>{money(row.billing.total_micros, row.billing.currency)}</Text>
            </View>) : <Text style={styles.secondary}>No calculated charges. Configure a rate card to calculate them.</Text>}
          </Card>
        </>}

        {report && activeSection === "workspaces" && <Card>
          <Text style={styles.cardTitle}>Workspaces ({report.total_workspaces})</Text>
          {report.workspaces.length ? report.workspaces.map((row) => <View key={row.workspace_id} style={styles.workspaceRow}>
            <Text style={styles.metricValue}>{row.workspace_name}</Text><Text style={styles.secondary}>{row.owner_name ?? "No owner name"} · {row.owner_email ?? "No owner email"}</Text><Text style={styles.secondary}>{row.plan.toUpperCase()} · AI drafts {row.billing.ai_drafts} · charge {money(row.billing.total_micros, row.billing.currency)}</Text><Text style={styles.secondary}>Provider cost {money(row.billing.provider_cost_micros, row.billing.currency)}</Text>
            {meters.map((meter) => <Text key={meter} style={styles.secondary}>{meter.replace("_", " ")}: {row.billing.meters.find((line) => line.meter === meter)?.used_units ?? 0}</Text>)}
            {row.filtered_message_groups.length > 0 && row.filtered_message_groups.map((group) => <Text key={`${group.channel}-${group.purpose}-${group.provider}-${group.outcome}`} style={styles.secondary}>{group.channel} · {group.purpose} · {group.provider} · {group.outcome}: {group.quantity}</Text>)}
          </View>) : <Text style={styles.secondary}>No workspaces match these filters.</Text>}
          <View style={styles.pagination}><Text style={styles.secondary}>{report.total_workspaces ? `${report.offset + 1}–${Math.min(report.offset + report.limit, report.total_workspaces)} of ${report.total_workspaces}` : "No matching workspaces"}</Text><View style={styles.chips}><Choice label="Previous" selected={false} disabled={offset === 0} onPress={() => setOffset(Math.max(0, offset - report.limit))} /><Choice label="Next" selected={false} disabled={report.next_offset === null} onPress={() => { if (report.next_offset !== null) setOffset(report.next_offset); }} /></View></View>
        </Card>}

        {activeSection === "billing" && <Card>
          <Text style={styles.cardTitle}>Versioned usage rates</Text><Text style={styles.secondary}>The same rate card and calculation are shown to each workspace. Saving rates does not charge customers.</Text>
          {rateCards.slice(0, 4).map((card) => <Text key={card.id} style={styles.secondary}>Version {card.version} · {card.currency} · effective {card.effective_month}</Text>)}
          <Text style={styles.fieldLabel}>Effective month (YYYY-MM)</Text><TextInput value={effectiveMonth} onChangeText={setEffectiveMonth} maxLength={7} style={styles.input} />
          <Text style={styles.fieldLabel}>Currency code</Text><TextInput value={currency} onChangeText={(value) => setCurrency(value.toUpperCase())} maxLength={3} autoCapitalize="characters" style={styles.input} />
          {rules.map((rule, index) => <View key={`${rule.plan}-${rule.meter}`} style={styles.rateRule}>
            <Text style={styles.metricValue}>{rule.plan.toUpperCase()} · {rule.meter.replace("_", " ")}</Text>
            <Text style={styles.fieldLabel}>Unit price</Text><TextInput value={rule.unit_price} onChangeText={(value) => updateRule(index, { unit_price: value })} keyboardType="decimal-pad" placeholder="0.00" style={styles.input} />
            <Text style={styles.fieldLabel}>Included units</Text><TextInput value={rule.included_units} onChangeText={(value) => updateRule(index, { included_units: value })} keyboardType="number-pad" style={styles.input} />
            {rule.meter !== "ai_draft" && <><Text style={styles.fieldLabel}>Billable outcomes</Text><View style={styles.chips}>{outcomes.filter((item) => item !== "completed").map((item) => <Choice key={item} label={item} selected={rule.billable_outcomes.includes(item)} onPress={() => updateRule(index, { billable_outcomes: rule.billable_outcomes.includes(item) ? rule.billable_outcomes.filter((value) => value !== item) : [...rule.billable_outcomes, item] })} />)}</View></>}
          </View>)}
          <PrimaryButton label="Save versioned rate card" busy={busy} onPress={() => void saveRates()} />
        </Card>}

        {activeSection === "defaults" && <Card>
          <Text style={styles.cardTitle}>Automatic acknowledgment defaults</Text><Text style={styles.secondary}>Workspaces can inherit these defaults or define their own values.</Text>
          <View style={styles.switchRow}><Text style={styles.secondary}>Enable by default</Text><Switch value={defaults.auto_ack_enabled} onValueChange={(value) => setDefaults((current) => ({ ...current, auto_ack_enabled: value }))} /></View>
          <Text style={styles.fieldLabel}>Wait before sending (seconds)</Text><TextInput value={String(defaults.auto_ack_delay_seconds)} onChangeText={(value) => setDefaults((current) => ({ ...current, auto_ack_delay_seconds: Number(value) || 0 }))} keyboardType="number-pad" style={styles.input} />
          <Text style={styles.fieldLabel}>Default acknowledgment message</Text><TextInput value={defaults.auto_ack_message} onChangeText={(value) => setDefaults((current) => ({ ...current, auto_ack_message: value }))} multiline maxLength={1000} textAlignVertical="top" style={[styles.input, styles.messageInput]} />
          <Text style={styles.secondary}>Already scheduled messages keep their original send time and message.</Text>
          <PrimaryButton label="Save workspace defaults" busy={busy} onPress={() => void saveDefaults()} />
        </Card>}

        {activeSection === "integrations" && <Card>
          <Text style={styles.cardTitle}>Shopify app readiness</Text>
          <Text style={[styles.integrationState, shopify?.ready ? styles.ready : styles.notReady]}>{shopify?.ready ? "Ready for workspace connections" : "Setup required"}</Text>
          <Text style={styles.secondary}>Shopify app credentials stay in Render environment variables. This screen reports setup status and never displays secret values.</Text>
          {shopify?.requirements.map((item) => <View key={item.name} style={styles.requirementRow}><Text style={styles.secondary}>{item.name}</Text><Text style={item.configured ? styles.ready : styles.notReady}>{item.configured ? "Set" : "Missing"}</Text></View>)}
          <Text style={styles.secondary}>Requested scope: {shopify?.required_scope ?? "read_orders"} · API {shopify?.api_version ?? "—"}</Text>
          <Text style={styles.secondary}>{shopify?.protected_data_note}</Text>
          <Text style={styles.secondary}>After setup, a workspace owner connects the store and approves access with Shopify.</Text>
        </Card>}
      </ScrollView>
    </Page>
  );
}

function Choice({ label, selected, onPress, disabled = false }: { label: string; selected: boolean; onPress: () => void; disabled?: boolean }) {
  return <Pressable accessibilityRole="button" accessibilityState={{ selected, disabled }} disabled={disabled} onPress={onPress} style={[styles.choice, selected && styles.choiceSelected, disabled && styles.dimmed]}><Text style={[styles.choiceText, selected && styles.choiceTextSelected]}>{label}</Text></Pressable>;
}

function Metric({ title, value }: { title: string; value: string }) {
  return <View style={styles.metric}><Text style={styles.metricLabel}>{title}</Text><Text numberOfLines={2} style={styles.metricValue}>{value}</Text></View>;
}

const styles = StyleSheet.create({
  content: { gap: 13, paddingBottom: 32 }, center: { flex: 1, alignItems: "center", justifyContent: "center", gap: 12 }, backLink: { color: colors.primary, fontSize: 12, fontWeight: "800", paddingVertical: 5 },
  eyebrow: { color: colors.primary, fontSize: 10, fontWeight: "800", letterSpacing: 1.1 }, title: { color: colors.ink, fontSize: 26, fontWeight: "900", marginTop: 3 },
  secondary: { color: colors.muted, fontSize: 12, lineHeight: 18 }, cardTitle: { color: colors.ink, fontSize: 16, fontWeight: "800" }, fieldLabel: { color: colors.muted, fontSize: 11, fontWeight: "700", marginTop: 4 },
  input: { minHeight: 42, paddingHorizontal: 10, borderWidth: 1, borderColor: colors.line, borderRadius: 9, backgroundColor: "white", color: colors.ink, fontSize: 13 }, messageInput: { minHeight: 96, paddingTop: 10 },
  notice: { color: "#28734f", backgroundColor: "#eaf7ef", borderRadius: 9, padding: 10, fontSize: 12 }, menu: { flexDirection: "row", gap: 6, paddingRight: 20 }, menuItem: { paddingHorizontal: 12, paddingVertical: 10, borderWidth: 1, borderColor: colors.line, borderRadius: 10, backgroundColor: colors.surface }, menuItemSelected: { borderColor: colors.primary, backgroundColor: colors.primarySoft }, menuText: { color: colors.muted, fontSize: 11, fontWeight: "700" }, menuTextSelected: { color: colors.primary },
  summaryGrid: { flexDirection: "row", flexWrap: "wrap", gap: 9 }, metric: { width: "48%", minHeight: 76, padding: 11, borderWidth: 1, borderColor: colors.line, borderRadius: 11, backgroundColor: colors.surface, gap: 7 }, metricLabel: { color: colors.muted, fontSize: 10 }, metricValue: { color: colors.ink, fontSize: 13, fontWeight: "800" },
  chips: { flexDirection: "row", flexWrap: "wrap", gap: 6 }, choice: { paddingHorizontal: 10, paddingVertical: 7, borderWidth: 1, borderColor: colors.line, borderRadius: 16, backgroundColor: colors.surface }, choiceSelected: { borderColor: colors.primary, backgroundColor: colors.primarySoft }, choiceText: { color: colors.muted, fontSize: 10, fontWeight: "600" }, choiceTextSelected: { color: colors.primary }, dimmed: { opacity: 0.45 },
  pieLayout: { flexDirection: "row", alignItems: "center", justifyContent: "space-around", gap: 10, marginTop: 12 }, pieWrap: { width: 164, height: 164, alignItems: "center", justifyContent: "center" }, pieCenter: { position: "absolute", alignItems: "center", justifyContent: "center" }, pieTotal: { color: colors.ink, fontSize: 22, fontWeight: "900" }, pieLabel: { color: colors.muted, fontSize: 10 }, legend: { flex: 1, gap: 13 }, legendRow: { flexDirection: "row", alignItems: "center", gap: 7 }, legendDot: { width: 9, height: 9, borderRadius: 5 },
  barRow: { flexDirection: "row", alignItems: "center", gap: 8, marginTop: 12 }, barName: { width: 90, color: colors.muted, fontSize: 10 }, barTrack: { flex: 1, height: 10, overflow: "hidden", borderRadius: 10, backgroundColor: "#edf1f7" }, barFill: { height: "100%", borderRadius: 10, backgroundColor: colors.primary }, barValue: { width: 76, color: colors.ink, fontSize: 10, fontWeight: "700", textAlign: "right" },
  workspaceRow: { gap: 5, paddingVertical: 12, borderBottomWidth: 1, borderColor: colors.line }, pagination: { gap: 9, paddingTop: 12 }, rateRule: { gap: 7, paddingVertical: 13, borderBottomWidth: 1, borderColor: colors.line }, switchRow: { flexDirection: "row", alignItems: "center", justifyContent: "space-between" }, integrationState: { fontSize: 13, fontWeight: "800" }, ready: { color: "#23764d" }, notReady: { color: "#a3453d" }, requirementRow: { flexDirection: "row", justifyContent: "space-between", gap: 10, paddingVertical: 8, borderBottomWidth: 1, borderColor: colors.line },
});
