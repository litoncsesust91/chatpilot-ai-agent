import { useEffect, useState } from "react";
import AuthForm from "./components/AuthForm";
import Dashboard from "./components/Dashboard";
import PlatformAdminPage from "./components/PlatformAdminPage";
import { api } from "./lib/api";

export default function App() {
  const [authenticated, setAuthenticated] = useState<boolean | null>(null);
  const isAdminPanel = window.location.pathname.replace(/\/+$/, "") === "/adminpanel";
  const resetToken = window.location.pathname.endsWith("/reset-password")
    ? new URLSearchParams(window.location.search).get("token") ?? ""
    : "";
  useEffect(() => {
    if (isAdminPanel) return;
    if (resetToken) {
      setAuthenticated(false);
      return;
    }
    api("/api/auth/me").then(() => setAuthenticated(true)).catch(() => setAuthenticated(false));
  }, [isAdminPanel, resetToken]);
  if (isAdminPanel) return <PlatformAdminPage />;
  return (
    <main className="welcome-shell">
      <header className="brand"><span className="brand-mark">C</span><span>ChatPilot</span></header>
      {authenticated === null ? <section className="welcome-card"><p className="intro">Loading your workspace…</p></section> : authenticated ? <Dashboard onLogout={() => setAuthenticated(false)} /> : <section className="welcome-card">
        <p className="eyebrow">CUSTOMER SUPPORT, WITH A HUMAN IN CONTROL</p>
        <h1>Better support starts with the right context.</h1>
        <p className="intro">ChatPilot prepares grounded reply drafts from your support knowledge. You review every answer before it goes to a customer.</p>
        <div className="status-row"><span className="status-dot" /> Learning MVP foundation is ready</div>
        <div className="feature-grid">
          <article><span>01</span><h2>Bring your knowledge</h2><p>Add FAQs and policies that your team can trust.</p></article>
          <article><span>02</span><h2>Review every draft</h2><p>See the source for each answer and edit before sending.</p></article>
          <article><span>03</span><h2>Escalate uncertainty</h2><p>When the answer is not covered, ChatPilot asks a person.</p></article>
        </div>
        <AuthForm onAuthenticated={() => setAuthenticated(true)} initialResetToken={resetToken} />
      </section>}
      <footer>Private by design · Human-approved replies · Workspace-scoped data · <a href="/privacy">Privacy policy</a> · <a href="/data-deletion">Delete data</a></footer>
    </main>
  );
}
