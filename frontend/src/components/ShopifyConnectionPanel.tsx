import { useCallback, useEffect, useState } from "react";
import { ApiError, api } from "../lib/api";

type ShopifyStatus = {
  configured: boolean;
  public_app: boolean;
  connected: boolean;
  required_scope: string;
  shop: { name: string | null; domain: string; status: string; connected_at: string } | null;
};

type ShopifyPrivacyRequest = { id: string; shopify_request_id: string; received_at: string };

function explain(reason: unknown): string {
  return reason instanceof ApiError ? reason.message : "Could not update the Shopify connection.";
}

export default function ShopifyConnectionPanel({ owner }: { owner: boolean }) {
  const [status, setStatus] = useState<ShopifyStatus | null>(null);
  const [confirming, setConfirming] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [privacyRequests, setPrivacyRequests] = useState<ShopifyPrivacyRequest[]>([]);
  const [pendingInstallClaim, setPendingInstallClaim] = useState(false);

  const refresh = useCallback(async () => {
    const next = await api<ShopifyStatus>("/api/shopify/status");
    setStatus(next);
  }, []);

  const refreshPrivacyRequests = useCallback(async () => {
    if (!owner) return;
    setPrivacyRequests(await api<ShopifyPrivacyRequest[]>("/api/shopify/privacy-requests"));
  }, [owner]);

  const claimPendingInstall = useCallback(async () => {
    if (!owner) {
      setError("A workspace owner must finish linking this Shopify store.");
      return;
    }
    setBusy(true);
    setError("");
    try {
      await api<{ connected: boolean; shop_domain: string }>("/api/shopify/pending-install/claim", {
        method: "POST",
      });
      await refresh();
      setPendingInstallClaim(false);
      setNotice("Shopify is connected to this workspace.");
      const currentUrl = new URL(window.location.href);
      currentUrl.searchParams.delete("shopify_connection");
      window.history.replaceState({}, "", currentUrl);
    } catch (reason) {
      setError(explain(reason));
    } finally {
      setBusy(false);
    }
  }, [owner, refresh]);

  useEffect(() => {
    void refresh().catch((reason: unknown) => setError(explain(reason)));
    void refreshPrivacyRequests().catch((reason: unknown) => setError(explain(reason)));
    const url = new URL(window.location.href);
    const result = url.searchParams.get("shopify_connection");
    if (result) {
      if (result === "workspace_required") {
        setPendingInstallClaim(true);
        if (owner) void claimPendingInstall();
      }
      setNotice(result === "connected"
        ? "Shopify store connected."
        : result === "opened"
          ? ""
        : result === "workspace_required"
          ? "Shopify approved the app. Link it to a workspace to finish setup."
        : result === "store_in_use"
          ? "This Shopify store is already connected to a workspace."
          : "Shopify connection did not finish. Start again from this workspace.");
      if (result !== "workspace_required") {
        url.searchParams.delete("shopify_connection");
        window.history.replaceState({}, "", url);
      }
    }
  }, [claimPendingInstall, owner, refresh, refreshPrivacyRequests]);

  async function downloadPrivacyExport(requestId: string) {
    setError("");
    try {
      const data = await api<Record<string, unknown>>(
        `/api/shopify/privacy-requests/${encodeURIComponent(requestId)}/export`,
      );
      const url = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], { type: "application/json" }));
      const link = document.createElement("a");
      link.href = url;
      link.download = `shopify-customer-data-${requestId}.json`;
      link.click();
      URL.revokeObjectURL(url);
    } catch (reason) {
      setError(explain(reason));
    }
  }

  async function completePrivacyRequest(requestId: string) {
    setError("");
    try {
      await api<void>(`/api/shopify/privacy-requests/${encodeURIComponent(requestId)}/complete`, { method: "POST" });
      await refreshPrivacyRequests();
      setNotice("Privacy request marked complete.");
    } catch (reason) {
      setError(explain(reason));
    }
  }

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
          {owner && !status?.public_app && <button className="primary-button" disabled={busy || !status?.configured} onClick={() => setConfirming(true)}>{needsReauthorization ? "Reconnect Shopify" : "Connect Shopify"}</button>}
          {owner && status?.public_app && <p className="billing-disabled">Open ChatPilot from this storeâ€™s Shopify Admin to connect it to a workspace.</p>}
          {!owner && <p className="billing-disabled">Only a workspace owner can connect a Shopify store.</p>}
          {status && !status.configured && <small className="billing-disabled">Shopify connection is not available until the application owner configures the Shopify app.</small>}
        </>}
      <small className="billing-disabled">Requested permission: <code>{status?.required_scope ?? "read_orders"}</code>. Order contact fields need Shopify protected-customer-data access before verification can be enabled.</small>
      {owner && privacyRequests.length > 0 && <div className="shopify-privacy-requests">
        <h3>Shopify customer data requests</h3>
        <p className="billing-disabled">Shopify requires these requests to be handled promptly. Download the export, deliver the requested information to the customer through your approved process, then mark the request complete. The export contains customer conversation data.</p>
        {privacyRequests.map((item) => <div className="shopify-privacy-request" key={item.id}>
          <span>Received {new Date(item.received_at).toLocaleString()}</span>
          <button type="button" className="quiet-button" onClick={() => void downloadPrivacyExport(item.id)}>Download export</button>
          <button type="button" className="quiet-button" onClick={() => void completePrivacyRequest(item.id)}>Mark complete</button>
        </div>)}
      </div>}
      {pendingInstallClaim && <div className="shopify-privacy-requests">
        <h3>Finish connecting Shopify</h3>
        <p className="billing-disabled">Shopify approved ChatPilot. Link the approved store to this workspace as its owner to finish setup.</p>
        {owner
          ? <button type="button" className="primary-button" disabled={busy} onClick={() => void claimPendingInstall()}>{busy ? "Linking Shopify…" : "Link approved store"}</button>
          : <p className="billing-disabled">Sign in as a workspace owner to link the approved store.</p>}
      </div>}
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
