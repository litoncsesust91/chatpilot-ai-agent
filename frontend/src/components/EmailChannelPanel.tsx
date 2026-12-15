import { useEffect, useState } from "react";
import { ApiError, api } from "../lib/api";

type ChannelStatus = {
  connected: boolean;
  inbound_address: string | null;
  provider_ready: boolean;
  last_received_at: string | null;
};

type Props = { owner: boolean };

export default function EmailChannelPanel({ owner }: Props) {
  const [status, setStatus] = useState<ChannelStatus | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api<ChannelStatus>("/api/channels/email")
      .then(setStatus)
      .catch((reason: unknown) => setError(explain(reason)));
  }, []);

  async function connect() {
    setBusy(true);
    setError("");
    try {
      setStatus(await api<ChannelStatus>("/api/channels/email/connect", { method: "POST" }));
    } catch (reason) {
      setError(explain(reason));
    } finally {
      setBusy(false);
    }
  }

  async function disconnect() {
    setBusy(true);
    setError("");
    try {
      setStatus(await api<ChannelStatus>("/api/channels/email", { method: "DELETE" }));
    } catch (reason) {
      setError(explain(reason));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="panel email-channel-panel">
      <div className="billing-heading">
        <div>
          <h2>Email inbox</h2>
          <p>Forward support email to ChatPilot. Replies are sent only after human approval.</p>
        </div>
        <span className={`plan-badge ${status?.connected ? "pro" : "free"}`}>
          {status?.connected ? "Connected" : "Not connected"}
        </span>
      </div>
      {status?.connected && status.inbound_address ? (
        <div className="email-channel-address">
          {!status.provider_ready && (
            <p className="billing-pending" role="status">
              The email provider configuration is currently unavailable. New inbound mail or
              replies may fail until the operator restores it.
            </p>
          )}
          <label htmlFor="inbound-address">Forward customer support messages to</label>
          <input id="inbound-address" value={status.inbound_address} readOnly />
          <small>
            Add a forwarding rule in your support mailbox. The first email received here will
            confirm the connection.
          </small>
          {status.last_received_at && (
            <small>Last email received: {new Date(status.last_received_at).toLocaleString()}</small>
          )}
          {owner && (
            <button className="quiet-button" disabled={busy} onClick={() => void disconnect()}>
              Disconnect email
            </button>
          )}
        </div>
      ) : (
        <div className="email-channel-address">
          {!status?.provider_ready && (
            <p className="billing-disabled">
              Email setup is not available until the ChatPilot email provider and domain are
              configured.
            </p>
          )}
          {owner && (
            <button
              className="primary-button"
              disabled={busy || !status?.provider_ready}
              onClick={() => void connect()}
            >
              {busy ? "Connecting…" : "Create forwarding address"}
            </button>
          )}
        </div>
      )}
      {error && <p className="form-error" role="alert">{error}</p>}
    </section>
  );
}

function explain(reason: unknown): string {
  return reason instanceof ApiError ? reason.message : "Email channel settings could not be loaded.";
}
