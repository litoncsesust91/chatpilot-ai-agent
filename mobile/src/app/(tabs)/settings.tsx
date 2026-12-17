import { useCallback, useEffect, useState } from "react";
import { Alert, Linking, Pressable, RefreshControl, ScrollView, StyleSheet, Text, TextInput, View } from "react-native";
import { router } from "expo-router";
import * as Crypto from "expo-crypto";
import { ApiError, type Profile } from "../../lib/api";
import { colors } from "../../lib/theme";
import { useAuth } from "../../providers/auth-provider";
import { Card, InlineError, Page, PrimaryButton } from "../../components/ui";

type EmailChannel = { connected: boolean; inbound_address: string | null; provider_ready: boolean; last_received_at: string | null };
type BillingStatus = { plan: string; status: string; current_period_end: string | null; payments_enabled: boolean };
const tones = ["professional", "friendly", "concise"];

export default function SettingsScreen() {
  const { request, signOut, refreshProfile } = useAuth();
  const [profile, setProfile] = useState<Profile | null>(null);
  const [workspaceName, setWorkspaceName] = useState("");
  const [tone, setTone] = useState("friendly");
  const [autoAckUseDefaults, setAutoAckUseDefaults] = useState(true);
  const [autoAckEnabled, setAutoAckEnabled] = useState(true);
  const [autoAckDelay, setAutoAckDelay] = useState("60");
  const [autoAckMessage, setAutoAckMessage] = useState("");
  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [email, setEmail] = useState<EmailChannel>({ connected: false, inbound_address: null, provider_ready: false, last_received_at: null });
  const [billing, setBilling] = useState<BillingStatus | null>(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [refreshing, setRefreshing] = useState(false);
  const [busy, setBusy] = useState(false);

  const refresh = useCallback(async () => {
    try {
      const [nextProfile, nextEmail, nextBilling] = await Promise.all([
        request<Profile>("/api/auth/me"),
        request<EmailChannel>("/api/channels/email"),
        request<BillingStatus>("/api/billing/status"),
      ]);
      setProfile(nextProfile);
      setWorkspaceName(nextProfile.workspace.name);
      setTone(nextProfile.workspace.tone_preset);
      setAutoAckUseDefaults(nextProfile.workspace.auto_ack_use_defaults);
      setAutoAckEnabled(nextProfile.workspace.auto_ack_enabled);
      setAutoAckDelay(String(nextProfile.workspace.auto_ack_delay_seconds));
      setAutoAckMessage(nextProfile.workspace.auto_ack_message);
      setEmail(nextEmail);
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
      await request("/api/workspace", { method: "PATCH", body: JSON.stringify({ name: workspaceName.trim(), tone_preset: tone, ...acknowledgmentSettings }) });
      const updated = await refreshProfile();
      setProfile(updated); setWorkspaceName(updated.workspace.name); setTone(updated.workspace.tone_preset);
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
        {profile && <>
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
                <View style={styles.toggleCopy}><Text style={styles.toggleTitle}>Use platform admin defaults</Text><Text style={styles.secondary}>Inherit the service-wide wait time, message, and enabled state.</Text></View>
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
            <Text style={styles.label}>Plan and billing</Text>
            <Text style={styles.value}>{(billing?.plan ?? profile.plan).toUpperCase()} · {billing?.status ?? "Loading"}</Text>
            {!!billing?.current_period_end && <Text style={styles.secondary}>Current period ends {new Date(billing.current_period_end).toLocaleDateString()}</Text>}
            {owner && billing?.payments_enabled && (billing.plan.toLowerCase() === "pro" ? <PrimaryButton label="Manage billing" busy={busy} onPress={() => void openBilling("/api/billing/portal")} /> : <PrimaryButton label="View plans" busy={busy} onPress={() => void openBilling("/api/billing/checkout")} />)}
          </Card>
          <Card>
            <Text style={styles.label}>Usage this period</Text>
            <Text style={styles.value}>AI drafts: {usage?.drafts_used ?? 0} used · {usage?.drafts_reserved ?? 0} reserved · {usage?.draft_limit ?? 0} limit</Text>
            <Text style={styles.secondary}>Approved AI replies: {usage?.value_metrics.approved_ai_replies ?? 0} · Helpful: {usage?.value_metrics.helpful_drafts ?? 0} · Needs improvement: {usage?.value_metrics.unhelpful_drafts ?? 0}</Text>
          </Card>
          <Card>
            <Text style={styles.label}>Recent AI runs</Text>
            {usage?.recent_runs.length ? usage.recent_runs.slice(0, 5).map((run) => <View key={run.id} style={styles.run}><Text style={styles.runTitle}>{run.status} · {run.model}</Text><Text style={styles.secondary}>{new Date(run.created_at).toLocaleString()} · {run.cost_usd == null ? "Cost unavailable" : `$${run.cost_usd.toFixed(4)}`}</Text></View>) : <Text style={styles.secondary}>No AI runs recorded in this period.</Text>}
          </Card>
        </>}
        <Card><Text style={styles.label}>Mobile app</Text><Text style={styles.secondary}>Your data stays in your ChatPilot workspace. AI draft requests use the provider configured by the service owner.</Text></Card>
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
  toggleRow: { minHeight: 58, flexDirection: "row", alignItems: "center", justifyContent: "space-between", gap: 12, borderTopWidth: 1, borderColor: colors.line, paddingTop: 10 }, toggleCopy: { flex: 1, gap: 3 }, toggleTitle: { color: colors.ink, fontWeight: "700", fontSize: 13 }, toggleValue: { minWidth: 48, textAlign: "center", color: colors.muted, fontWeight: "800", borderWidth: 1, borderColor: colors.line, borderRadius: 18, paddingHorizontal: 10, paddingVertical: 6 }, toggleValueOn: { color: colors.primary, borderColor: colors.primary, backgroundColor: colors.primarySoft }, fieldLabel: { color: colors.muted, fontSize: 12, fontWeight: "700" }, messageInput: { minHeight: 86, paddingTop: 10 },
  notice: { color: colors.success, backgroundColor: "#e8f8f2", padding: 11, borderRadius: 9, overflow: "hidden" }, run: { gap: 3, borderTopWidth: 1, borderColor: colors.line, paddingTop: 8 }, runTitle: { color: colors.ink, fontWeight: "700", textTransform: "capitalize" },
  signOut: { minHeight: 48, alignItems: "center", justifyContent: "center", backgroundColor: colors.surface, borderWidth: 1, borderColor: colors.line, borderRadius: 12 }, signOutText: { color: colors.danger, fontWeight: "800" },
});
