import { useCallback, useEffect, useState } from "react";
import { Alert, Linking, Pressable, RefreshControl, ScrollView, StyleSheet, Text, TextInput, View } from "react-native";
import { router } from "expo-router";
import * as Crypto from "expo-crypto";
import { ApiError, type Profile } from "../../lib/api";
import { colors } from "../../lib/theme";
import { useAuth } from "../../providers/auth-provider";
import { Card, InlineError, Page, PrimaryButton } from "../../components/ui";

type EmailChannel = { connected: boolean; inbound_address: string | null; provider_ready: boolean; last_received_at: string | null };
type ShopifyStatus = { configured: boolean; connected: boolean; required_scope: string; shop: { name: string | null; domain: string; status: string; connected_at: string } | null };
type BillingStatus = { plan: string; status: string; current_period_end: string | null; payments_enabled: boolean };
type BillingPreview = {
  configured: boolean;
  period: string;
  currency: string | null;
  rate_card: { id: string; version: number } | null;
  calculation_id: string | null;
  total_micros: number | null;
  provider_cost_micros: number;
  meters: { meter: string; used_units: number; included_units: number; billable_units: number; unit_price_micros: number; charge_micros: number }[];
  message_groups: { channel: string; purpose: string; provider: string; outcome: string; quantity: number; provider_cost_micros: number }[];
};
type SettingsSection = "workspace" | "security" | "channels" | "billing" | "usage";
const settingsSections: { id: SettingsSection; title: string }[] = [
  { id: "workspace", title: "Workspace" }, { id: "security", title: "Change password" },
  { id: "channels", title: "Channels" }, { id: "billing", title: "Billing" }, { id: "usage", title: "Usage and value" },
];
const tones = ["professional", "friendly", "concise"];

export default function SettingsScreen() {
  const { request, signOut, refreshProfile } = useAuth();
  const [profile, setProfile] = useState<Profile | null>(null);
  const [activeSection, setActiveSection] = useState<SettingsSection>("workspace");
  const [workspaceName, setWorkspaceName] = useState("");
  const [tone, setTone] = useState("friendly");
  const [verificationMethod, setVerificationMethod] = useState<"phone" | "email">("phone");
  const [autoAckUseDefaults, setAutoAckUseDefaults] = useState(true);
  const [autoAckEnabled, setAutoAckEnabled] = useState(true);
  const [autoAckDelay, setAutoAckDelay] = useState("60");
  const [autoAckMessage, setAutoAckMessage] = useState("");
  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [email, setEmail] = useState<EmailChannel>({ connected: false, inbound_address: null, provider_ready: false, last_received_at: null });
  const [shopify, setShopify] = useState<ShopifyStatus>({ configured: false, connected: false, required_scope: "read_orders", shop: null });
  const [billing, setBilling] = useState<BillingStatus | null>(null);
  const [usageBilling, setUsageBilling] = useState<BillingPreview | null>(null);
  const [billingPeriod, setBillingPeriod] = useState(() => new Date().toISOString().slice(0, 7));
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [refreshing, setRefreshing] = useState(false);
  const [busy, setBusy] = useState(false);

  const refresh = useCallback(async () => {
    try {
      const [nextProfile, nextEmail, nextBilling, nextShopify] = await Promise.all([
        request<Profile>("/api/auth/me"),
        request<EmailChannel>("/api/channels/email"),
        request<BillingStatus>("/api/billing/status"),
        request<ShopifyStatus>("/api/shopify/status"),
      ]);
      setProfile(nextProfile);
      setWorkspaceName(nextProfile.workspace.name);
      setTone(nextProfile.workspace.tone_preset);
      setVerificationMethod(nextProfile.workspace.order_verification_method);
      setAutoAckUseDefaults(nextProfile.workspace.auto_ack_use_defaults);
      setAutoAckEnabled(nextProfile.workspace.auto_ack_enabled);
      setAutoAckDelay(String(nextProfile.workspace.auto_ack_delay_seconds));
      setAutoAckMessage(nextProfile.workspace.auto_ack_message);
      setEmail(nextEmail);
      setShopify(nextShopify);
      setBilling(nextBilling);
      setError("");
    } catch (reason) {
      setError(reason instanceof ApiError ? reason.message : "Could not load workspace settings.");
    } finally {
      setRefreshing(false);
    }
  }, [request]);

  // Fetch settings after the screen mounts.
  // eslint-disable-next-line react-hooks/set-state-in-effect
  useEffect(() => { void refresh(); }, [refresh]);

  useEffect(() => {
    if (profile?.workspace.role !== "owner") {
      return;
    }
    let active = true;
    request<BillingPreview>(`/api/usage/billing?period=${encodeURIComponent(billingPeriod)}`)
      .then((result) => { if (active) setUsageBilling(result); })
      .catch((reason: unknown) => { if (active) setError(reason instanceof ApiError ? reason.message : "Could not load usage billing."); });
    return () => { active = false; };
  }, [request, billingPeriod, profile?.workspace.role]);

  const handleShopifyReturn = useCallback((url: string) => {
    try {
      const parsed = new URL(url);
      if (parsed.protocol !== "chatpilot:") return;
      const result = parsed.searchParams.get("shopify_connection");
      if (!result) return;
      setNotice(result === "connected" ? "Shopify store connected." : "Shopify connection did not finish. Start again from this workspace.");
      void refresh();
    } catch {
      // Ignore malformed or unrelated deep links.
    }
  }, [refresh]);

  useEffect(() => {
    let active = true;
    const subscription = Linking.addEventListener("url", ({ url }) => handleShopifyReturn(url));
    void Linking.getInitialURL().then((url) => {
      if (active && url) handleShopifyReturn(url);
    });
    return () => { active = false; subscription.remove(); };
  }, [handleShopifyReturn]);

  const owner = profile?.workspace.role === "owner";
  const isPro = profile?.plan.toLowerCase() === "pro";

  async function saveWorkspace() {
    if (!profile || !workspaceName.trim()) return;
    const delaySeconds = Number(autoAckDelay);
    if (!autoAckUseDefaults && (!Number.isInteger(delaySeconds) || delaySeconds < 15 || delaySeconds > 86_400)) {
      setError("Wait time must be between 15 and 86,400 seconds.");
      return;
    }
    if (!autoAckUseDefaults && !autoAckMessage.trim()) {
      setError("Enter an automatic acknowledgment message.");
      return;
    }
    setBusy(true); setError(""); setNotice("");
    try {
      const acknowledgmentSettings = autoAckUseDefaults
        ? { auto_ack_use_defaults: true, auto_ack_enabled: null, auto_ack_delay_seconds: null, auto_ack_message: null }
        : { auto_ack_use_defaults: false, auto_ack_enabled: autoAckEnabled, auto_ack_delay_seconds: delaySeconds, auto_ack_message: autoAckMessage.trim() };
      await request("/api/workspace", { method: "PATCH", body: JSON.stringify({ name: workspaceName.trim(), tone_preset: tone, order_verification_method: verificationMethod, ...acknowledgmentSettings }) });
      const updated = await refreshProfile();
      setProfile(updated); setWorkspaceName(updated.workspace.name); setTone(updated.workspace.tone_preset);
      setVerificationMethod(updated.workspace.order_verification_method);
      setAutoAckUseDefaults(updated.workspace.auto_ack_use_defaults);
      setAutoAckEnabled(updated.workspace.auto_ack_enabled);
      setAutoAckDelay(String(updated.workspace.auto_ack_delay_seconds));
      setAutoAckMessage(updated.workspace.auto_ack_message);
      setNotice("Workspace settings saved.");
    } catch (reason) { setError(reason instanceof ApiError ? reason.message : "Could not save workspace settings."); }
    finally { setBusy(false); }
  }

  async function changePassword() {
    setError(""); setNotice("");
    if (newPassword !== confirmPassword) {
      setError("The new passwords do not match.");
      return;
    }
    setBusy(true);
    try {
      const result = await request<{ message: string }>("/api/auth/change-password", {
        method: "POST",
        body: JSON.stringify({ current_password: currentPassword, new_password: newPassword }),
      });
      setCurrentPassword(""); setNewPassword(""); setConfirmPassword("");
      setNotice(result.message);
    } catch (reason) { setError(reason instanceof ApiError ? reason.message : "Could not change your password."); }
    finally { setBusy(false); }
  }

  async function connectEmail() {
    setBusy(true); setError(""); setNotice("");
    try {
      await request("/api/channels/email/connect", { method: "POST" });
      setNotice("Email channel connected."); await refresh();
    } catch (reason) { setError(reason instanceof ApiError ? reason.message : "Could not connect the email channel."); }
    finally { setBusy(false); }
  }

  function disconnectEmail() {
    Alert.alert("Disconnect email?", "New customer email will stop appearing in this workspace.", [
      { text: "Cancel", style: "cancel" },
      { text: "Disconnect", style: "destructive", onPress: () => void doDisconnectEmail() },
    ]);
  }

  async function doDisconnectEmail() {
    setBusy(true); setError("");
    try { await request("/api/channels/email", { method: "DELETE" }); setNotice("Email channel disconnected."); await refresh(); }
    catch (reason) { setError(reason instanceof ApiError ? reason.message : "Could not disconnect email."); }
    finally { setBusy(false); }
  }

  function confirmShopifyConnection() {
    Alert.alert(
      "Connect your Shopify store",
      "Open Shopify in this browser and sign in as a store owner or administrator. Shopify will identify the store and ask you to approve read-only order access. ChatPilot does not scan browser tabs or ask for your Shopify password.",
      [
        { text: "Cancel", style: "cancel" },
        { text: "Continue to Shopify", onPress: () => void startShopifyConnection() },
      ],
    );
  }

  async function startShopifyConnection() {
    setBusy(true); setError(""); setNotice("");
    try {
      const result = await request<{ handoff_url: string }>("/api/shopify/connect/start", {
        method: "POST", body: JSON.stringify({ client: "mobile" }),
      });
      const parsed = new URL(result.handoff_url);
      if (parsed.protocol !== "https:" || parsed.username || parsed.password) throw new Error("The Shopify connection link was invalid.");
      await Linking.openURL(parsed.toString());
    } catch (reason) {
      setError(reason instanceof ApiError ? reason.message : reason instanceof Error ? reason.message : "Could not open Shopify.");
    } finally { setBusy(false); }
  }

  async function disconnectShopify() {
    setBusy(true); setError("");
    try {
      await request("/api/shopify/connection", { method: "DELETE" });
      await refresh();
      setNotice("Shopify was disconnected from this workspace. Remove ChatPilot from the store’s Shopify admin apps to revoke its Shopify installation.");
    } catch (reason) { setError(reason instanceof ApiError ? reason.message : "Could not disconnect Shopify."); }
    finally { setBusy(false); }
  }

  async function openBilling(path: "/api/billing/checkout" | "/api/billing/portal") {
    setBusy(true); setError("");
    try {
      const result = await request<{ url: string }>(path, { method: "POST", headers: path.endsWith("checkout") ? { "Idempotency-Key": Crypto.randomUUID() } : undefined });
      const parsed = new URL(result.url);
      if (parsed.protocol !== "https:" || parsed.username || parsed.password) throw new Error("The billing link was invalid.");
      await Linking.openURL(parsed.toString());
    } catch (reason) { setError(reason instanceof ApiError ? reason.message : reason instanceof Error ? reason.message : "Could not open billing."); }
    finally { setBusy(false); }
  }

  function confirmSignOut() {
    Alert.alert("Sign out?", "You can sign back in at any time.", [
      { text: "Cancel", style: "cancel" },
      { text: "Sign out", style: "destructive", onPress: () => void signOut() },
    ]);
  }

  const usage = profile?.usage;
  return (
    <Page>
      <ScrollView contentContainerStyle={styles.content} refreshControl={<RefreshControl refreshing={refreshing} onRefresh={() => { setRefreshing(true); void refresh(); }} tintColor={colors.primary} />}>
        <View><Text style={styles.eyebrow}>ACCOUNT</Text><Text style={styles.title}>Settings</Text></View>
        {error ? <InlineError>{error}</InlineError> : null}
        {notice ? <Text accessibilityRole="status" style={styles.notice}>{notice}</Text> : null}
        <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={styles.sectionMenu}>
          {settingsSections.map((section) => <Pressable key={section.id} accessibilityRole="tab" accessibilityState={{ selected: activeSection === section.id }} onPress={() => { if (section.id !== "security") { setCurrentPassword(""); setNewPassword(""); setConfirmPassword(""); } setActiveSection(section.id); }} style={[styles.sectionMenuItem, activeSection === section.id && styles.sectionMenuSelected]}><Text style={[styles.sectionMenuText, activeSection === section.id && styles.sectionMenuTextSelected]}>{section.title}</Text></Pressable>)}
        </ScrollView>
        {profile && <>
          {activeSection === "workspace" && <>
          <Card>
            <Text style={styles.label}>Workspace</Text>
            <TextInput value={workspaceName} onChangeText={setWorkspaceName} editable={owner && !busy} maxLength={120} style={styles.input} accessibilityLabel="Workspace name" />
            <Text style={styles.secondary}>{profile.user.email} · {profile.workspace.role}</Text>
            <Text style={styles.label}>Reply tone</Text>
            <View style={styles.options}>{tones.map((option) => {
              const locked = option !== "friendly" && !isPro;
              return <Pressable key={option} disabled={!owner || locked || busy} onPress={() => setTone(option)} style={[styles.option, tone === option && styles.optionSelected, locked && styles.locked]}><Text style={[styles.optionText, tone === option && styles.optionTextSelected]}>{option}{locked ? " · Pro" : ""}</Text></Pressable>;
            })}</View>
            <Text style={styles.label}>Automatic acknowledgment</Text>
            <Text style={styles.secondary}>Send a preset message if no reply has been sent after the selected wait time.</Text>
            {owner ? <>
              <Pressable accessibilityRole="switch" accessibilityState={{ checked: autoAckUseDefaults }} disabled={busy} onPress={() => setAutoAckUseDefaults((value) => !value)} style={styles.toggleRow}>
                <View style={styles.toggleCopy}><Text style={styles.toggleTitle}>Use application owner settings</Text><Text style={styles.secondary}>Inherit the default wait time, message, and enabled state configured in the central control room.</Text></View>
                <Text style={[styles.toggleValue, autoAckUseDefaults && styles.toggleValueOn]}>{autoAckUseDefaults ? "On" : "Off"}</Text>
              </Pressable>
              <Pressable accessibilityRole="switch" accessibilityState={{ checked: autoAckEnabled }} disabled={busy || autoAckUseDefaults} onPress={() => setAutoAckEnabled((value) => !value)} style={[styles.toggleRow, autoAckUseDefaults && styles.locked]}>
                <View style={styles.toggleCopy}><Text style={styles.toggleTitle}>Enable acknowledgment</Text><Text style={styles.secondary}>The timer starts when a customer message arrives.</Text></View>
                <Text style={[styles.toggleValue, autoAckEnabled && styles.toggleValueOn]}>{autoAckEnabled ? "On" : "Off"}</Text>
              </Pressable>
              <Text style={styles.fieldLabel}>Wait time (seconds)</Text>
              <TextInput value={autoAckDelay} onChangeText={setAutoAckDelay} editable={!busy && !autoAckUseDefaults} keyboardType="number-pad" maxLength={5} style={[styles.input, autoAckUseDefaults && styles.locked]} accessibilityLabel="Automatic acknowledgment wait time in seconds" />
              <Text style={styles.fieldLabel}>Acknowledgment message</Text>
              <TextInput value={autoAckMessage} onChangeText={setAutoAckMessage} editable={!busy && !autoAckUseDefaults} multiline maxLength={1000} textAlignVertical="top" style={[styles.input, styles.messageInput, autoAckUseDefaults && styles.locked]} accessibilityLabel="Automatic acknowledgment message" />
            </> : <Text style={styles.secondary}>Only a workspace owner can change these settings.</Text>}
            {owner && <PrimaryButton label="Save workspace settings" busy={busy} disabled={!workspaceName.trim()} onPress={() => void saveWorkspace()} />}
            {!owner && <Text style={styles.secondary}>Only a workspace owner can change these settings.</Text>}
          </Card>
          <Card>
            <Text style={styles.label}>Order verification</Text>
            <Text style={styles.secondary}>Customers must verify an order before its status can be shared. The code is sent to the contact saved on the Shopify order, and the customer replies in the existing support conversation.</Text>
            <View style={styles.options}>
              {(["phone", "email"] as const).map((method) => <Pressable key={method} accessibilityRole="radio" accessibilityState={{ checked: verificationMethod === method }} disabled={!owner || busy} onPress={() => setVerificationMethod(method)} style={[styles.option, verificationMethod === method && styles.optionSelected, !owner && styles.locked]}><Text style={[styles.optionText, verificationMethod === method && styles.optionTextSelected]}>{method === "phone" ? "Phone code (default)" : "Email code"}</Text></Pressable>)}
            </View>
            {!owner && <Text style={styles.secondary}>Only a workspace owner can change this setting.</Text>}
            {owner && <Text style={styles.secondary}>The choice takes effect when you save workspace settings.</Text>}
          </Card>
          </>}
          {activeSection === "security" && <Card>
            <Text style={styles.label}>Change password</Text>
            <Text style={styles.secondary}>You can change your password here without email setup. Enter your current password to confirm it’s your account.</Text>
            <Text style={styles.fieldLabel}>Current password</Text>
            <TextInput value={currentPassword} onChangeText={setCurrentPassword} editable={!busy} secureTextEntry autoComplete="current-password" maxLength={128} style={styles.input} accessibilityLabel="Current password" />
            <Text style={styles.fieldLabel}>New password (12 characters minimum)</Text>
            <TextInput value={newPassword} onChangeText={setNewPassword} editable={!busy} secureTextEntry autoComplete="new-password" maxLength={128} style={styles.input} accessibilityLabel="New password" />
            <Text style={styles.fieldLabel}>Confirm new password</Text>
            <TextInput value={confirmPassword} onChangeText={setConfirmPassword} editable={!busy} secureTextEntry autoComplete="new-password" maxLength={128} style={styles.input} accessibilityLabel="Confirm new password" />
            <PrimaryButton label="Change password" busy={busy} disabled={newPassword.length < 12 || !currentPassword || !confirmPassword} onPress={() => void changePassword()} />
          </Card>}
          {activeSection === "channels" && <>
          <Card>
            <Text style={styles.label}>Change password</Text>
            <Text style={styles.secondary}>You can change your password here without email setup. Enter your current password to confirm it’s your account.</Text>
            <Text style={styles.fieldLabel}>Current password</Text>
            <TextInput value={currentPassword} onChangeText={setCurrentPassword} editable={!busy} secureTextEntry autoComplete="current-password" maxLength={128} style={styles.input} accessibilityLabel="Current password" />
            <Text style={styles.fieldLabel}>New password (12 characters minimum)</Text>
            <TextInput value={newPassword} onChangeText={setNewPassword} editable={!busy} secureTextEntry autoComplete="new-password" maxLength={128} style={styles.input} accessibilityLabel="New password" />
            <Text style={styles.fieldLabel}>Confirm new password</Text>
            <TextInput value={confirmPassword} onChangeText={setConfirmPassword} editable={!busy} secureTextEntry autoComplete="new-password" maxLength={128} style={styles.input} accessibilityLabel="Confirm new password" />
            <PrimaryButton label="Change password" busy={busy} disabled={newPassword.length < 12 || !currentPassword || !confirmPassword} onPress={() => void changePassword()} />
          </Card>
          <Card>
            <Text style={styles.label}>Email connection</Text>
            {email.connected ? <><Text style={styles.value}>Connected · {email.inbound_address}</Text>{owner && <PrimaryButton label="Disconnect email" busy={busy} onPress={disconnectEmail} />}</> : <>
              <Text style={styles.secondary}>Connect the workspace email provider to receive and send customer email.</Text>
              {!email.provider_ready && <Text style={styles.secondary}>Email provider setup is not available yet. Ask the service owner to configure it.</Text>}
              {owner && <PrimaryButton label="Connect email" busy={busy} disabled={!email.provider_ready} onPress={() => void connectEmail()} />}
              {!owner && <Text style={styles.secondary}>Only a workspace owner can connect email.</Text>}
            </>}
          </Card>
          <Card>
            <Text style={styles.label}>Shopify store</Text>
            <Text style={styles.secondary}>Connect one Shopify store to this workspace for read-only order status support.</Text>
            {shopify.connected && shopify.shop ? <>
              <Text style={styles.value}>{shopify.shop.name ?? shopify.shop.domain}</Text>
              <Text style={styles.secondary}>{shopify.shop.domain} · {shopify.shop.status === "connected" ? "Connected" : "Reconnect required"}</Text>
              {owner && <PrimaryButton label="Disconnect Shopify" busy={busy} onPress={disconnectShopify} />}
            </> : <>
              {owner && <PrimaryButton label={shopify.shop?.status === "reauth_required" ? "Reconnect Shopify" : "Connect Shopify"} busy={busy} disabled={!shopify.configured} onPress={confirmShopifyConnection} />}
              {!owner && <Text style={styles.secondary}>Only a workspace owner can connect a Shopify store.</Text>}
              {!shopify.configured && <Text style={styles.secondary}>Shopify connection is not available until the application owner configures the Shopify app.</Text>}
            </>}
            <Text style={styles.secondary}>Permission requested: {shopify.required_scope}. Shopify protected-customer-data access is also required before order contact verification can be used.</Text>
          </Card>
          </>}
          {activeSection === "billing" && <Card>
            <Text style={styles.label}>Plan and billing</Text>
            <Text style={styles.value}>{(billing?.plan ?? profile.plan).toUpperCase()} · {billing?.status ?? "Loading"}</Text>
            {!!billing?.current_period_end && <Text style={styles.secondary}>Current period ends {new Date(billing.current_period_end).toLocaleDateString()}</Text>}
            {owner && billing?.payments_enabled && (billing.plan.toLowerCase() === "pro" ? <PrimaryButton label="Manage billing" busy={busy} onPress={() => void openBilling("/api/billing/portal")} /> : <PrimaryButton label="View plans" busy={busy} onPress={() => void openBilling("/api/billing/checkout")} />)}
          </Card>}
          {owner && activeSection === "usage" && <Card>
            <Text style={styles.label}>Usage and billing preview</Text>
            <Text style={styles.secondary}>This is the same monthly calculation shown to the application owner. It is a preview; it does not charge your workspace.</Text>
            <Text style={styles.fieldLabel}>Billing month (YYYY-MM)</Text>
            <TextInput value={billingPeriod} onChangeText={setBillingPeriod} maxLength={7} autoCapitalize="none" keyboardType="numbers-and-punctuation" style={styles.input} accessibilityLabel="Billing month" />
            {!usageBilling ? <Text style={styles.secondary}>Loading usage calculation…</Text> : <>
              {!usageBilling.configured && <Text style={styles.secondary}>Usage is recorded, but the platform owner has not configured a rate card for this month.</Text>}
              {usageBilling.configured && <>
                <Text style={styles.value}>{usageBilling.currency?.toUpperCase()} {(usageBilling.total_micros! / 1_000_000).toFixed(2)} estimated charges</Text>
                <Text style={styles.secondary}>Rate card v{usageBilling.rate_card?.version} · Calculation {usageBilling.calculation_id?.slice(0, 8)}</Text>
                {usageBilling.meters.map((meter) => <Text key={meter.meter} style={styles.secondary}>{meter.meter}: {meter.used_units} used · {meter.included_units} included · {(meter.charge_micros / 1_000_000).toFixed(2)} charged</Text>)}
              </>}
              <Text style={styles.secondary}>Provider costs recorded: {(usageBilling.provider_cost_micros / 1_000_000).toFixed(2)} {usageBilling.currency?.toUpperCase() ?? "USD"} (shown separately, not added to your calculated charge).</Text>
              {usageBilling.message_groups.map((group) => <Text key={`${group.channel}-${group.purpose}-${group.provider}-${group.outcome}`} style={styles.secondary}>{group.channel} · {group.purpose} · {group.provider} · {group.outcome}: {group.quantity}</Text>)}
            </>}
            <Text style={styles.label}>AI usage</Text>
            <Text style={styles.value}>AI drafts: {usage?.drafts_used ?? 0} used · {usage?.drafts_reserved ?? 0} reserved · {usage?.draft_limit ?? 0} limit</Text>
            <Text style={styles.secondary}>Approved AI replies: {usage?.value_metrics.approved_ai_replies ?? 0} · Helpful: {usage?.value_metrics.helpful_drafts ?? 0} · Needs improvement: {usage?.value_metrics.unhelpful_drafts ?? 0}</Text>
          </Card>}
          {activeSection === "usage" && <Card>
            <Text style={styles.label}>Recent AI runs</Text>
            {usage?.recent_runs.length ? usage.recent_runs.slice(0, 5).map((run) => <View key={run.id} style={styles.run}><Text style={styles.runTitle}>{run.status} · {run.model}</Text><Text style={styles.secondary}>{new Date(run.created_at).toLocaleString()} · {run.cost_usd == null ? "Cost unavailable" : `$${run.cost_usd.toFixed(4)}`}</Text></View>) : <Text style={styles.secondary}>No AI runs recorded in this period.</Text>}
          </Card>}
        </>}
        {activeSection === "workspace" && <Card><Text style={styles.label}>Mobile app</Text><Text style={styles.secondary}>Your data stays in your ChatPilot workspace. AI draft requests use the provider configured by the service owner.</Text></Card>}
        <Pressable style={styles.signOut} onPress={confirmSignOut}><Text style={styles.signOutText}>Sign out</Text></Pressable>
        <Pressable onPress={() => router.push("/(tabs)/dashboard")}><Text style={styles.secondary}>Back to dashboard</Text></Pressable>
      </ScrollView>
    </Page>
  );
}

const styles = StyleSheet.create({
  content: { gap: 14, paddingBottom: 28 }, eyebrow: { color: colors.primary, fontWeight: "800", fontSize: 10, letterSpacing: 1.1 },
  title: { color: colors.ink, fontWeight: "800", fontSize: 27, marginTop: 3 }, label: { color: colors.muted, fontSize: 12, fontWeight: "700", textTransform: "uppercase", letterSpacing: 0.5 },
  value: { color: colors.ink, fontWeight: "800", fontSize: 15 }, secondary: { color: colors.muted, fontSize: 13, lineHeight: 19 }, input: { backgroundColor: "#fff", borderWidth: 1, borderColor: colors.line, borderRadius: 10, minHeight: 46, paddingHorizontal: 11, color: colors.ink },
  options: { flexDirection: "row", flexWrap: "wrap", gap: 7 }, option: { borderWidth: 1, borderColor: colors.line, borderRadius: 20, paddingHorizontal: 11, paddingVertical: 7 }, optionSelected: { borderColor: colors.primary, backgroundColor: colors.primarySoft }, locked: { opacity: 0.5 }, optionText: { color: colors.muted, fontSize: 12, textTransform: "capitalize" }, optionTextSelected: { color: colors.primary, fontWeight: "800" },
  sectionMenu: { flexDirection: "row", gap: 6, paddingRight: 18 }, sectionMenuItem: { paddingHorizontal: 12, paddingVertical: 9, borderWidth: 1, borderColor: colors.line, borderRadius: 10, backgroundColor: "#fff" }, sectionMenuSelected: { borderColor: colors.primary, backgroundColor: colors.primarySoft }, sectionMenuText: { color: colors.muted, fontSize: 10, fontWeight: "700" }, sectionMenuTextSelected: { color: colors.primary },
  toggleRow: { minHeight: 58, flexDirection: "row", alignItems: "center", justifyContent: "space-between", gap: 12, borderTopWidth: 1, borderColor: colors.line, paddingTop: 10 }, toggleCopy: { flex: 1, gap: 3 }, toggleTitle: { color: colors.ink, fontWeight: "700", fontSize: 13 }, toggleValue: { minWidth: 48, textAlign: "center", color: colors.muted, fontWeight: "800", borderWidth: 1, borderColor: colors.line, borderRadius: 18, paddingHorizontal: 10, paddingVertical: 6 }, toggleValueOn: { color: colors.primary, borderColor: colors.primary, backgroundColor: colors.primarySoft }, fieldLabel: { color: colors.muted, fontSize: 12, fontWeight: "700" }, messageInput: { minHeight: 86, paddingTop: 10 },
  notice: { color: colors.success, backgroundColor: "#e8f8f2", padding: 11, borderRadius: 9, overflow: "hidden" }, run: { gap: 3, borderTopWidth: 1, borderColor: colors.line, paddingTop: 8 }, runTitle: { color: colors.ink, fontWeight: "700", textTransform: "capitalize" },
  signOut: { minHeight: 48, alignItems: "center", justifyContent: "center", backgroundColor: colors.surface, borderWidth: 1, borderColor: colors.line, borderRadius: 12 }, signOutText: { color: colors.danger, fontWeight: "800" },
});
