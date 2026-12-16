import { useCallback, useEffect, useState } from "react";
import { ApiError, api } from "../lib/api";
import { channelStatusSummary } from "../lib/channels";

type ChannelAccount = {
  id: string;
  provider: string;
  display_name: string;
  status: string;
  connected_at: string;
  last_error_code: string | null;
};
type ConnectStart = {
  provider: string;
  authorization_url: string | null;
  state: string;
  meta_app_id: string;
  graph_api_version: string;
  whatsapp_config_id: string | null;
};

declare global {
  interface Window {
    FB?: {
      init(options: { appId: string; cookie: boolean; xfbml: boolean; version: string }): void;
      login(
        callback: (response: { authResponse?: { code?: string } }) => void,
        options: Record<string, unknown>,
      ): void;
    };
  }
}

const providers = [
  { id: "facebook", label: "Facebook Messenger", description: "Choose which Facebook Pages should appear in your inbox." },
  { id: "instagram", label: "Instagram", description: "Connect a professional account and handle DMs here." },
  { id: "whatsapp", label: "WhatsApp", description: "Connect a WhatsApp Business phone number." },
];

export default function MetaChannelsPanel({ owner }: { owner: boolean }) {
  const [accounts, setAccounts] = useState<ChannelAccount[]>([]);
  const [readinessLoaded, setReadinessLoaded] = useState(false);
  const [metaReady, setMetaReady] = useState(false);
  const [webhookReady, setWebhookReady] = useState(false);
  const [whatsappReady, setWhatsappReady] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [whatsappPin, setWhatsappPin] = useState("");

  const refresh = useCallback(async () => {
    const result = await api<{
      items: ChannelAccount[];
      meta_channels_ready: boolean;
      meta_webhook_ready: boolean;
      whatsapp_signup_ready: boolean;
    }>("/api/channels/accounts");
    setAccounts(result.items);
    setMetaReady(result.meta_channels_ready);
    setWebhookReady(result.meta_webhook_ready);
    setWhatsappReady(result.whatsapp_signup_ready);
    setReadinessLoaded(true);
  }, []);

  useEffect(() => {
    const sync = () => void refresh().catch((reason: unknown) => setError(explain(reason)));
    sync();
    const interval = window.setInterval(() => {
      if (document.visibilityState === "visible") sync();
    }, 15_000);
    const url = new URL(window.location.href);
    const result = url.searchParams.get("channel_connection");
    if (result) {
      setNotice(result === "connected"
        ? "Channel account connected."
        : result === "choose_accounts"
          ? "Choose which Facebook Pages to add to your inbox."
          : result === "account_in_use"
            ? "This Meta account is already connected to another ChatPilot workspace. Disconnect it there before connecting it here."
          : "Connection did not finish. Try again.");
      url.searchParams.delete("channel_connection");
      window.history.replaceState({}, "", url);
    }
    return () => window.clearInterval(interval);
  }, [refresh]);

  async function startConnection(provider: string) {
    setBusy(provider);
    setError("");
    setNotice("");
    try {
      const start = await api<ConnectStart>(`/api/channels/oauth/${provider}/start`, { method: "POST" });
      if (provider === "whatsapp") {
        await connectWhatsApp(start, whatsappPin);
        await refresh();
        setWhatsappPin("");
        setNotice("WhatsApp account connected.");
      } else if (start.authorization_url) {
        window.location.assign(start.authorization_url);
      }
    } catch (reason) {
      setError(explain(reason));
    } finally {
      setBusy(null);
    }
  }

  async function disconnect(accountId: string) {
    setBusy(accountId);
    setError("");
    try {
      const disconnected = await api<ChannelAccount>(`/api/channels/accounts/${accountId}`, { method: "DELETE" });
      await refresh();
      setNotice(disconnected.last_error_code === "provider_disconnect_incomplete"
        ? "Disconnected in ChatPilot. Meta could not confirm webhook cleanup; review the app's connected assets."
        : "Channel account disconnected.");
    } catch (reason) {
      setError(explain(reason));
    } finally {
      setBusy(null);
    }
  }

  async function connectPage(accountId: string) {
    setBusy(accountId);
    setError("");
    try {
      const connected = await api<ChannelAccount>(`/api/channels/accounts/${accountId}/connect`, { method: "POST" });
      await refresh();
      setNotice(`${connected.display_name} is connected to your inbox.`);
    } catch (reason) {
      setError(explain(reason));
      await refresh().catch(() => undefined);
    } finally {
      setBusy(null);
    }
  }

  return <section className="panel meta-channel-panel">
    <div className="billing-heading"><div><h2>Messaging channels</h2><p>Connect business accounts once, then handle their conversations in one inbox.</p></div></div>
    <div className="meta-provider-grid">{providers.map((provider) => {
      const providerAccounts = accounts.filter((account) => account.provider === provider.id);
      const pending = providerAccounts.filter((account) => account.status === "pending_selection");
      const connecting = providerAccounts.filter((account) => account.status === "connecting");
      const connected = providerAccounts.filter((account) => !["pending_selection", "connecting"].includes(account.status));
      const reconnectRequired = connected.some((account) => account.status === "reauth_required");
      return <article className="meta-provider-card" key={provider.id}>
        <div className="meta-provider-top"><span className={`channel-mark ${provider.id}`}>{providerMark(provider.id)}</span><span className="plan-badge">{channelStatusSummary(providerAccounts)}</span></div>
        <h3>{provider.label}</h3><p>{provider.description}</p>
        {connected.map((account) => <div className="connected-account" key={account.id}><div><strong>{account.display_name}</strong><small>{account.status === "connected" ? "Ready" : "Reconnect required"}</small></div>{owner && <button className="quiet-button" disabled={busy !== null} onClick={() => void disconnect(account.id)}>Disconnect</button>}</div>)}
        {connecting.map((account) => <div className="connected-account" key={account.id}><div><strong>{account.display_name}</strong><small>{Date.now() - Date.parse(account.connected_at) >= 120_000 ? "Connection stopped. Resume it to finish." : "Connecting to Meta…"}</small></div>{owner && Date.now() - Date.parse(account.connected_at) >= 120_000 && <button className="quiet-button" disabled={busy !== null} onClick={() => void connectPage(account.id)}>Resume</button>}</div>)}
        {pending.map((account) => <div className="connected-account pending-account" key={account.id}><div><strong>{account.display_name}</strong><small>{account.last_error_code ? "Could not connect yet. Try again." : "Choose this Page to receive its messages here."}</small></div>{owner && <><button className="primary-button" disabled={busy !== null} onClick={() => void connectPage(account.id)}>{busy === account.id ? "Connecting…" : "Connect Page"}</button><button className="quiet-button" disabled={busy !== null} onClick={() => void disconnect(account.id)}>Skip</button></>}</div>)}
        {owner && provider.id === "whatsapp" && whatsappReady && <label className="whatsapp-pin-field">WhatsApp registration PIN<input aria-label="WhatsApp registration PIN" inputMode="numeric" autoComplete="one-time-code" maxLength={6} value={whatsappPin} disabled={busy !== null} onChange={(event) => setWhatsappPin(event.target.value.replace(/\D/g, ""))} placeholder="Choose a 6 digit PIN" /><small>Choose a PIN for Cloud API two-step verification. Keep it somewhere safe.</small></label>}
        {owner && <button className="primary-button" disabled={busy !== null || !metaReady || provider.id === "whatsapp" && (!whatsappReady || whatsappPin.length !== 6)} onClick={() => void startConnection(provider.id)}>{busy === provider.id ? "Connecting…" : reconnectRequired ? "Reconnect account" : connected.length ? "Connect another account" : "Connect account"}</button>}
      </article>;
    })}</div>
    {error && <p className="form-error" role="alert">{error}</p>}{notice && <p className="form-success" role="status">{notice}</p>}
    {!readinessLoaded
      ? <small className="meta-note" role="status">Checking channel setup…</small>
      : !metaReady
      ? <small className="meta-note" role="status">{webhookReady
        ? "Meta app settings are incomplete on this ChatPilot deployment. Ask the administrator to finish the app setup before connecting accounts."
        : "Meta app and webhook settings are incomplete on this ChatPilot deployment. Ask the administrator to finish both before connecting accounts."}</small>
      : !whatsappReady
        ? <small className="meta-note" role="status">Facebook Messenger and Instagram are ready to connect. WhatsApp signup still needs its Meta configuration.</small>
        : <small className="meta-note">Meta may require account permissions and app review before connections work outside developer test accounts.</small>}
  </section>;
}

async function connectWhatsApp(start: ConnectStart, pin: string): Promise<void> {
  if (!start.whatsapp_config_id || !start.meta_app_id) {
    throw new Error("WhatsApp setup is not configured yet.");
  }
  await loadMetaSdk();
  if (!window.FB) throw new Error("Meta sign-in could not load. Try again.");
  window.FB.init({ appId: start.meta_app_id, cookie: true, xfbml: false, version: start.graph_api_version });
  const signup = await new Promise<{
    code: string;
    waba_id: string;
    phone_number_id: string;
    signup_event: string;
  }>((resolve, reject) => {
    let code = "";
    let signupEvent = "FINISH";
    let assets: { waba_id: string; phone_number_id: string } | null = null;
    let finished = false;
    const timeout = window.setTimeout(() => {
      window.removeEventListener("message", onMessage);
      reject(new Error("WhatsApp setup timed out. Try connecting again."));
    }, 120_000);
    const complete = () => {
      if (code && assets && !finished) {
        finished = true;
        window.clearTimeout(timeout);
        window.removeEventListener("message", onMessage);
        resolve({ code, ...assets, signup_event: signupEvent });
      }
    };
    const onMessage = (event: MessageEvent) => {
      const origin = new URL(event.origin);
      if (origin.protocol !== "https:" || !(origin.hostname === "facebook.com" || origin.hostname.endsWith(".facebook.com"))) return;
      if (typeof event.data !== "string") return;
      try {
        const data = JSON.parse(event.data) as {
          type?: string;
          event?: string;
          data?: { waba_id?: string; phone_number_id?: string };
        };
        if ((data.type === "WA_EMBEDDED_SIGNUP" || data.event === "FINISH") &&
            data.data?.waba_id && data.data.phone_number_id) {
          assets = { waba_id: data.data.waba_id, phone_number_id: data.data.phone_number_id };
          signupEvent = data.event ?? "FINISH";
          complete();
        } else if (data.event === "CANCEL" || data.event === "ERROR") {
          window.clearTimeout(timeout);
          window.removeEventListener("message", onMessage);
          reject(new Error("WhatsApp setup was cancelled or could not finish."));
        }
      } catch { /* Ignore unrelated messages from the Meta SDK. */ }
    };
    window.addEventListener("message", onMessage);
    window.FB?.login((response) => {
      code = response.authResponse?.code ?? "";
      if (!code) {
        window.clearTimeout(timeout);
        window.removeEventListener("message", onMessage);
        reject(new Error("Meta did not complete sign-in. Please try again."));
      }
      complete();
    }, {
      config_id: start.whatsapp_config_id,
      response_type: "code",
      override_default_response_type: true,
      extras: { setup: {} },
    });
  });
  await api("/api/channels/oauth/whatsapp/complete", {
    method: "POST",
    body: JSON.stringify({ ...signup, pin, state: start.state }),
  });
}

function loadMetaSdk(): Promise<void> {
  if (window.FB) return Promise.resolve();
  return new Promise((resolve, reject) => {
    const script = document.createElement("script");
    script.src = "https://connect.facebook.net/en_US/sdk.js";
    script.async = true;
    script.onload = () => resolve();
    script.onerror = () => reject(new Error("Meta sign-in could not load. Try again."));
    document.head.appendChild(script);
  });
}

function providerMark(provider: string): string {
  return provider === "facebook" ? "f" : provider === "instagram" ? "◎" : "◉";
}

function explain(reason: unknown): string {
  return reason instanceof ApiError ? reason.message : reason instanceof Error ? reason.message : "Channel settings could not be loaded.";
}
