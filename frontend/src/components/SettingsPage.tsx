import { useEffect, useState, type FormEvent } from "react";
import { ApiError, api } from "../lib/api";
import BillingPanel from "./BillingPanel";
import EmailChannelPanel from "./EmailChannelPanel";
import MetaChannelsPanel from "./MetaChannelsPanel";
import ShopifyConnectionPanel from "./ShopifyConnectionPanel";
import UsageBillingPanel from "./UsageBillingPanel";

type Run = {
  id: string;
  model: string;
  status: string;
  prompt_tokens: number | null;
  completion_tokens: number | null;
  cost_usd: number | null;
  latency_ms: number | null;
};

type Props = {
  workspace: {
    name: string;
    role: string;
    tone_preset: string;
    order_verification_method: "phone" | "email";
    auto_ack_use_defaults: boolean;
    auto_ack_enabled: boolean;
    auto_ack_delay_seconds: number;
    auto_ack_message: string;
  };
  plan: string;
  usage: {
    drafts_used: number;
    draft_limit: number;
    recent_runs?: Run[];
    value_metrics?: {
      approved_ai_replies: number;
      helpful_drafts: number;
      unhelpful_drafts: number;
      email_conversations: number;
    };
  };
};

export default function SettingsPage({ workspace, plan, usage }: Props) {
  const [activeSection, setActiveSection] = useState<"workspace" | "security" | "channels" | "billing" | "usage">("workspace");
  const [name, setName] = useState(workspace.name);
  const [tonePreset, setTonePreset] = useState(workspace.tone_preset);
  const [verificationMethod, setVerificationMethod] = useState<"phone" | "email">(workspace.order_verification_method);
  const [autoAckUseDefaults, setAutoAckUseDefaults] = useState(workspace.auto_ack_use_defaults);
  const [autoAckEnabled, setAutoAckEnabled] = useState(workspace.auto_ack_enabled);
  const [autoAckDelay, setAutoAckDelay] = useState(workspace.auto_ack_delay_seconds);
  const [autoAckMessage, setAutoAckMessage] = useState(workspace.auto_ack_message);
  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [passwordError, setPasswordError] = useState("");
  const [passwordNotice, setPasswordNotice] = useState("");
  const [passwordBusy, setPasswordBusy] = useState(false);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState("");

  function selectSection(section: "workspace" | "security" | "channels" | "billing" | "usage") {
    if (section !== "security") {
      setCurrentPassword("");
      setNewPassword("");
      setConfirmPassword("");
      setPasswordError("");
    }
    setActiveSection(section);
  }

  useEffect(() => {
    setName(workspace.name);
    setTonePreset(workspace.tone_preset);
    setVerificationMethod(workspace.order_verification_method);
    setAutoAckUseDefaults(workspace.auto_ack_use_defaults);
    setAutoAckEnabled(workspace.auto_ack_enabled);
    setAutoAckDelay(workspace.auto_ack_delay_seconds);
    setAutoAckMessage(workspace.auto_ack_message);
  }, [
    workspace.name,
    workspace.tone_preset,
    workspace.order_verification_method,
    workspace.auto_ack_use_defaults,
    workspace.auto_ack_enabled,
    workspace.auto_ack_delay_seconds,
    workspace.auto_ack_message,
  ]);

  async function saveWorkspace(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    setSaved(false);
    if (!autoAckUseDefaults && new TextEncoder().encode(autoAckMessage).length > 1000) {
      setError("Acknowledgment message must be 1,000 UTF-8 bytes or fewer.");
      return;
    }
    try {
      const body: {
        name: string;
        tone_preset?: string;
        auto_ack_use_defaults?: boolean;
        auto_ack_enabled?: boolean | null;
        auto_ack_delay_seconds?: number | null;
        auto_ack_message?: string | null;
        order_verification_method?: "phone" | "email";
      } = { name };
      if (plan === "pro") body.tone_preset = tonePreset;
      if (workspace.role === "owner") {
        body.order_verification_method = verificationMethod;
        body.auto_ack_use_defaults = autoAckUseDefaults;
        body.auto_ack_enabled = autoAckUseDefaults ? null : autoAckEnabled;
        body.auto_ack_delay_seconds = autoAckUseDefaults ? null : autoAckDelay;
        body.auto_ack_message = autoAckUseDefaults ? null : autoAckMessage;
      }
      const result = await api<{
        name: string;
        tone_preset: string;
        auto_ack_use_defaults: boolean;
        auto_ack_enabled: boolean;
        auto_ack_delay_seconds: number;
        auto_ack_message: string;
        order_verification_method: "phone" | "email";
      }>("/api/workspace", {
        method: "PATCH",
        body: JSON.stringify(body),
      });
      setName(result.name);
      setTonePreset(result.tone_preset);
      setVerificationMethod(result.order_verification_method);
      setAutoAckUseDefaults(result.auto_ack_use_defaults);
      setAutoAckEnabled(result.auto_ack_enabled);
      setAutoAckDelay(result.auto_ack_delay_seconds);
      setAutoAckMessage(result.auto_ack_message);
      setSaved(true);
    } catch (reason) {
      setError(reason instanceof ApiError ? reason.message : "Could not save workspace settings.");
    }
  }

  async function savePassword(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setPasswordError("");
    setPasswordNotice("");
    if (newPassword !== confirmPassword) {
      setPasswordError("The new passwords do not match.");
      return;
    }
    setPasswordBusy(true);
    try {
      const result = await api<{ message: string }>("/api/auth/change-password", {
        method: "POST",
        body: JSON.stringify({ current_password: currentPassword, new_password: newPassword }),
      });
      setCurrentPassword("");
      setNewPassword("");
      setConfirmPassword("");
      setPasswordNotice(result.message);
    } catch (reason) {
      setPasswordError(reason instanceof ApiError ? reason.message : "Could not change your password.");
    } finally {
      setPasswordBusy(false);
    }
  }

  return (
    <div className="page-layout">
      <div className="page-title">
        <div><p className="eyebrow">WORKSPACE PREFERENCES</p><h1>Settings</h1><p>Manage your workspace and current plan.</p></div>
      </div>
      {error && <p className="form-error" role="alert">{error}</p>}
      <div className="settings-layout">
        <nav className="settings-submenu" aria-label="Settings sections">
          <button type="button" className={activeSection === "workspace" ? "selected" : ""} aria-current={activeSection === "workspace" ? "page" : undefined} onClick={() => selectSection("workspace")}>Workspace</button>
          <button type="button" className={activeSection === "security" ? "selected" : ""} aria-current={activeSection === "security" ? "page" : undefined} onClick={() => selectSection("security")}>Change password</button>
          <button type="button" className={activeSection === "channels" ? "selected" : ""} aria-current={activeSection === "channels" ? "page" : undefined} onClick={() => selectSection("channels")}>Channels</button>
          <button type="button" className={activeSection === "billing" ? "selected" : ""} aria-current={activeSection === "billing" ? "page" : undefined} onClick={() => selectSection("billing")}>Billing</button>
          <button type="button" className={activeSection === "usage" ? "selected" : ""} aria-current={activeSection === "usage" ? "page" : undefined} onClick={() => selectSection("usage")}>Usage and value</button>
        </nav>
        <div className="settings-content">
        {activeSection === "workspace" && <div className="settings-grid">
        <section className="panel settings-panel">
          <h2>Workspace profile</h2>
          <form onSubmit={(event) => void saveWorkspace(event)}>
            <label>Workspace name<input value={name} onChange={(event) => setName(event.target.value)} maxLength={120} required /></label>
            <label>AI reply tone<select value={tonePreset} disabled={plan !== "pro"} onChange={(event) => setTonePreset(event.target.value)}>
              <option value="professional">Professional</option>
              <option value="friendly">Friendly</option>
              <option value="concise">Concise</option>
            </select></label>
            {plan !== "pro" && <small className="billing-disabled">Tone presets are a Pro feature. The professional tone remains active on Free.</small>}
            <label>Order verification method<select value={verificationMethod} disabled={workspace.role !== "owner"} onChange={(event) => setVerificationMethod(event.target.value as "phone" | "email")}>
              <option value="phone">Phone code (default)</option>
              <option value="email">Email code</option>
            </select></label>
            <small className="billing-disabled">Customers verify using the contact saved on their Shopify order and reply in the existing support conversation. Verification becomes available when Shopify and a code-delivery provider are configured.</small>
            <div className="form-heading"><h2>Automatic acknowledgment</h2></div>
            <p className="billing-disabled">Send a receipt if no reply has been sent after the selected wait time. Application owner defaults are managed in the central control room.</p>
            {workspace.role === "owner" ? <>
              <label className="checkbox-label"><input type="checkbox" checked={autoAckUseDefaults} onChange={(event) => setAutoAckUseDefaults(event.target.checked)} />Use application owner settings</label>
              <label className="checkbox-label"><input type="checkbox" checked={autoAckEnabled} disabled={autoAckUseDefaults} onChange={(event) => setAutoAckEnabled(event.target.checked)} />Enable automatic acknowledgment</label>
              <label>Wait time (seconds)<input type="number" min={15} max={86400} step={1} value={autoAckDelay} disabled={autoAckUseDefaults} onChange={(event) => setAutoAckDelay(Number(event.target.value))} required /></label>
              <label>Acknowledgment message<textarea value={autoAckMessage} disabled={autoAckUseDefaults} onChange={(event) => setAutoAckMessage(event.target.value)} maxLength={1000} rows={3} required /></label>
            </> : <small className="billing-disabled">Only a workspace owner can change automatic acknowledgment settings.</small>}
            <button className="primary-button" disabled={workspace.role !== "owner"}>Save changes</button>
            {saved && <span className="form-success" role="status">Settings saved.</span>}
          </form>
          <div className="plan-summary"><span>Current plan</span><strong>{plan}</strong><small>{usage.drafts_used} of {usage.draft_limit} AI drafts used this month</small></div>
        </section>
        </div>}
        {activeSection === "security" && <section className="panel settings-panel password-settings-panel">
          <h2>Change password</h2>
          <p className="billing-disabled">You can change your password here without email setup. Enter your current password to confirm it’s your account.</p>
          <form onSubmit={(event) => void savePassword(event)}>
            <label>Current password<input type="password" autoComplete="current-password" value={currentPassword} onChange={(event) => setCurrentPassword(event.target.value)} required maxLength={128} /></label>
            <label>New password<input type="password" autoComplete="new-password" value={newPassword} onChange={(event) => setNewPassword(event.target.value)} required minLength={12} maxLength={128} /></label>
            <label>Confirm new password<input type="password" autoComplete="new-password" value={confirmPassword} onChange={(event) => setConfirmPassword(event.target.value)} required minLength={12} maxLength={128} /></label>
            {passwordError && <p className="form-error" role="alert">{passwordError}</p>}
            {passwordNotice && <p className="form-success" role="status">{passwordNotice}</p>}
            <button className="primary-button" disabled={passwordBusy}>{passwordBusy ? "Saving…" : "Change password"}</button>
          </form>
        </section>}
        {activeSection === "channels" && <div className="settings-grid">
        <EmailChannelPanel owner={workspace.role === "owner"} />
        <MetaChannelsPanel owner={workspace.role === "owner"} />
        <ShopifyConnectionPanel owner={workspace.role === "owner"} />
        </div>}
        {activeSection === "billing" && <div className="settings-grid">
          <BillingPanel />
          {workspace.role === "owner" && <UsageBillingPanel />}
        </div>}
        {activeSection === "usage" && <div className="settings-grid">
        <section className="panel usage-panel">
          <div className="billing-heading"><div><h2>Product value this period</h2><p>Use these workflow signals to assess whether ChatPilot saves support time.</p></div></div>
          <div className="value-metrics">
            <div><strong>{usage.value_metrics?.email_conversations ?? 0}</strong><span>Email conversations</span></div>
            <div><strong>{usage.value_metrics?.approved_ai_replies ?? 0}</strong><span>Approved AI replies</span></div>
            <div><strong>{usage.value_metrics?.helpful_drafts ?? 0}</strong><span>Helpful ratings</span></div>
            <div><strong>{usage.value_metrics?.unhelpful_drafts ?? 0}</strong><span>Needs work ratings</span></div>
          </div>
        </section>
        <section className="panel usage-panel">
          <div className="billing-heading"><div><h2>AI usage and cost</h2><p>Recent runs for this workspace. Content is never shown here.</p></div></div>
          {usage.recent_runs?.length ? (
            <div className="usage-table-wrap"><table><thead><tr><th>Status</th><th>Model</th><th>Tokens</th><th>Cost</th><th>Latency</th></tr></thead><tbody>
              {usage.recent_runs.map((run) => <tr key={run.id}><td>{run.status}</td><td>{run.model}</td><td>{(run.prompt_tokens ?? 0) + (run.completion_tokens ?? 0) || "Not reported"}</td><td>{run.cost_usd === null ? "Not configured" : `$${run.cost_usd.toFixed(4)}`}</td><td>{run.latency_ms === null ? "—" : `${run.latency_ms} ms`}</td></tr>)}
            </tbody></table></div>
          ) : <p className="billing-disabled">No AI runs yet.</p>}
        </section>
        </div>}
        </div>
      </div>
    </div>
  );
}
