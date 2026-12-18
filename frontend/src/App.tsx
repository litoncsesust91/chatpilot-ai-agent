import { useEffect, useState } from "react";
import AuthForm from "./components/AuthForm";
import Dashboard from "./components/Dashboard";
import PlatformAdminPage from "./components/PlatformAdminPage";
import { ApiError, api, isShopifyEmbedded } from "./lib/api";

export default function App() {
  const [authenticated, setAuthenticated] = useState<boolean | null>(null);
  const shopifyEmbedded = isShopifyEmbedded();
  const [shopifySessionReady, setShopifySessionReady] = useState(!shopifyEmbedded);
  const isAdminPanel = window.location.pathname.replace(/\/+$/, "") === "/adminpanel";
  const resetToken = window.location.pathname.endsWith("/reset-password")
    ? new URLSearchParams(window.location.search).get("token") ?? ""
    : "";
  const shopifyInstallPending = new URLSearchParams(window.location.search)
    .get("shopify_connection") === "workspace_required";
  useEffect(() => {
    if (isAdminPanel) return;
    if (resetToken && !shopifyEmbedded) {
      setAuthenticated(false);
      return;
    }
    api("/api/auth/me")
      .then(() => {
        setShopifySessionReady(true);
        setAuthenticated(true);
      })
      .catch((error: unknown) => {
        const validUnlinkedSession =
          error instanceof ApiError && error.code === "shopify_account_not_linked";
        setShopifySessionReady(!shopifyEmbedded || validUnlinkedSession);
        setAuthenticated(false);
      });
  }, [isAdminPanel, resetToken, shopifyEmbedded]);
  if (isAdminPanel) return <PlatformAdminPage />;
  if (shopifyEmbedded && authenticated !== null && !shopifySessionReady) {
    return (
      <main className="welcome-shell">
        <header className="brand"><span className="brand-mark">C</span><span>ChatPilot</span></header>
        <section className="welcome-card">
          <p className="eyebrow">SHOPIFY SESSION REQUIRED</p>
          <h1>Open ChatPilot from Shopify Admin.</h1>
          <p className="intro">
            Reload this page from your Shopify Admin app list so Shopify can refresh your secure session.
          </p>
          <button className="primary-button" type="button" onClick={() => window.location.reload()}>
            Reload secure session
          </button>
        </section>
        <footer><a href="/privacy">Privacy policy</a> · <a href="/data-deletion">Delete data</a></footer>
      </main>
    );
  }
  return (
    <main className="welcome-shell">
      <header className="brand"><span className="brand-mark">C</span><span>ChatPilot</span></header>
      {authenticated === null ? <section className="welcome-card"><p className="intro">Loading your workspace…</p></section> : authenticated ? <Dashboard onLogout={() => setAuthenticated(false)} /> : <section className="welcome-card">
        <p className="eyebrow">{shopifyInstallPending ? "SHOPIFY APPROVAL COMPLETE" : "CUSTOMER SUPPORT, WITH A HUMAN IN CONTROL"}</p>
        <h1>{shopifyInstallPending ? "Finish linking your Shopify store." : "Better support starts with the right context."}</h1>
        <p className="intro">{shopifyInstallPending
          ? "Sign in or create a ChatPilot workspace as its owner. The approved store will be securely linked to that workspace."
          : "ChatPilot prepares grounded reply drafts from your support knowledge. You review every answer before it goes to a customer."}</p>
        {!shopifyInstallPending && <>
          <div className="status-row"><span className="status-dot" /> Learning MVP foundation is ready</div>
          <div className="feature-grid">
            <article><span>01</span><h2>Bring your knowledge</h2><p>Add FAQs and policies that your team can trust.</p></article>
            <article><span>02</span><h2>Review every draft</h2><p>See the source for each answer and edit before sending.</p></article>
            <article><span>03</span><h2>Escalate uncertainty</h2><p>When the answer is not covered, ChatPilot asks a person.</p></article>
          </div>
        </>}
        <AuthForm onAuthenticated={() => setAuthenticated(true)} initialResetToken={resetToken} shopifyEmbedded={shopifyEmbedded} />
      </section>}
      <footer>Private by design · Human-approved replies · Workspace-scoped data · <a href="/privacy">Privacy policy</a> · <a href="/data-deletion">Delete data</a></footer>
    </main>
  );
}
