import { useCallback, useEffect, useState } from "react";
import { ApiError, api } from "../lib/api";

type ShopifyStatus = {
  configured: boolean;
  connected: boolean;
  required_scope: string;
  shop: { name: string | null; domain: string; status: string; connected_at: string } | null;
};

function explain(reason: unknown): string {
  return reason instanceof ApiError ? reason.message : "Could not update the Shopify connection.";
}

export default function ShopifyConnectionPanel({ owner }: { owner: boolean }) {
  const [status, setStatus] = useState<ShopifyStatus | null>(null);
  const [confirming, setConfirming] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const refresh = useCallback(async () => {
    const next = await api<ShopifyStatus>("/api/shopify/status");
    setStatus(next);
  }, []);

  useEffect(() => {
    void refresh().catch((reason: unknown) => setError(explain(reason)));
    const url = new URL(window.location.href);
    const result = url.searchParams.get("shopify_connection");
    if (result) {
      setNotice(result === "connected"
        ? "Shopify store connected."
        : result === "store_in_use"
          ? "This Shopify store is already connected to a workspace."
          : "Shopify connection did not finish. Start again from this workspace.");
      url.searchParams.delete("shopify_connection");
      window.history.replaceState({}, "", url);
    }
  }, [refresh]);

  async function connect() {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const result = await api<{ authorization_url: string }>("/api/shopify/connect/start", {
        method: "POST",
        body: JSON.stringify({ client: "web" }),
      });
      window.location.assign(result.authorization_url);
    } catch (reason) {
      setError(explain(reason));
      setBusy(false);
    }
  }

  async function disconnect() {
    setBusy(true);
    setError("");
    try {
      await api<void>("/api/shopify/connection", { method: "DELETE" });
      await refresh();
      setNotice("Shopify was disconnected from this workspace. You can also remove ChatPilot from the store’s Shopify admin apps.");
    } catch (reason) {
      setError(explain(reason));
    } finally {
      setBusy(false);
    }
  }

  const connected = status?.connected === true;
  const needsReauthorization = status?.shop?.status === "reauth_required";
  return <>
    <section className="panel shopify-connection-panel">
      <div className="billing-heading"><div><h2>Shopify store</h2><p>Connect one store to this workspace for read-only order status support.</p></div></div>
      {connected && status?.shop ? <div className="connected-account"><div><strong>{status.shop.name ?? status.shop.domain}</strong><small>{status.shop.domain} · {needsReauthorization ? "Reconnect required" : "Connected"}</small></div>{owner && <button className="quiet-button" disabled={busy} onClick={() => void disconnect()}>Disconnect</button>}</div>
        : <><p className="billing-disabled">Shopify opens its installation and approval flow. ChatPilot receives the store identity from Shopify’s signed request; it does not inspect your browser tabs or ask you to paste a store URL.</p>
          {owner && <button className="primary-button" disabled={busy || !status?.configured} onClick={() => setConfirming(true)}>{needsReauthorization ? "Reconnect Shopify" : "Connect Shopify"}</button>}
          {!owner && <p className="billing-disabled">Only a workspace owner can connect a Shopify store.</p>}
          {status && !status.configured && <small className="billing-disabled">Shopify connection is not available until the application owner configures the Shopify app.</small>}
        </>}
      <small className="billing-disabled">Requested permission: <code>{status?.required_scope ?? "read_orders"}</code>. Order contact fields need Shopify protected-customer-data access before verification can be enabled.</small>
      {error && <p className="form-error" role="alert">{error}</p>}{notice && <p className="form-success" role="status">{notice}</p>}
    </section>
    {confirming && <div className="shopify-modal-backdrop" role="presentation" onMouseDown={(event) => { if (event.target === event.currentTarget) setConfirming(false); }}>
      <section className="shopify-modal" role="dialog" aria-modal="true" aria-labelledby="shopify-modal-title">
        <h2 id="shopify-modal-title">Connect your Shopify store</h2>
        <p>Open Shopify in this browser and sign in as a store owner or administrator before continuing. Shopify will identify the store and ask you to approve ChatPilot’s <code>read_orders</code> access.</p>
        <p>ChatPilot does not read other tabs or request your Shopify password. The connection is active only after Shopify approves the app.</p>
        <div className="shopify-modal-actions"><button className="quiet-button" disabled={busy} onClick={() => setConfirming(false)}>Cancel</button><button className="primary-button" disabled={busy || !status?.configured} onClick={() => void connect()}>{busy ? "Opening Shopify…" : "Continue to Shopify"}</button></div>
      </section>
    </div>}
  </>;
}
