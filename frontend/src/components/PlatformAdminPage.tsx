import { useCallback, useEffect, useState } from "react";
import AuthForm from "./AuthForm";
import PlatformControlRoom from "./PlatformControlRoom";
import { ApiError, api } from "../lib/api";

type AccessState = "checking" | "sign_in" | "allowed" | "denied" | "unavailable";

export default function PlatformAdminPage() {
  const [access, setAccess] = useState<AccessState>("checking");

  const verifyAccess = useCallback(async () => {
    try {
      await api("/api/platform/session");
      setAccess("allowed");
    } catch (reason) {
      if (reason instanceof ApiError && reason.status === 403) setAccess("denied");
      else if (reason instanceof ApiError && reason.status === 401) setAccess("sign_in");
      else setAccess("unavailable");
    }
  }, []);

  useEffect(() => { void verifyAccess(); }, [verifyAccess]);

  async function signOut() {
    try {
      await api("/api/auth/logout", { method: "POST" });
      setAccess("sign_in");
    } catch {
      setAccess("unavailable");
    }
  }

  return (
    <main className="welcome-shell platform-admin-shell">
      <header className="brand">
        <a className="brand-mark" href="/" aria-label="ChatPilot home">C</a>
        <span>ChatPilot</span>
        <a className="platform-back-link" href="/">Workspace app</a>
        {access === "allowed" && <button className="quiet-button platform-signout" onClick={() => void signOut()}>Sign out</button>}
      </header>
      {access === "checking" && <section className="welcome-card"><p className="intro">Checking application-owner access...</p></section>}
      {access === "sign_in" && <section className="welcome-card platform-login-card">
        <p className="eyebrow">APPLICATION OWNER</p>
        <h1>Sign in to the control room.</h1>
        <p className="intro">Use the application-owner account configured for ChatPilot.</p>
        <AuthForm adminOnly onAuthenticated={() => void verifyAccess()} />
      </section>}
      {access === "denied" && <section className="welcome-card">
        <p className="eyebrow">APPLICATION OWNER</p>
        <h1>Access denied.</h1>
        <p className="intro">This account is not configured as a ChatPilot application owner.</p>
        <button className="quiet-button platform-back-button" onClick={() => void signOut()}>Sign out and use another account</button>
      </section>}
      {access === "unavailable" && <section className="welcome-card">
        <p className="eyebrow">APPLICATION OWNER</p>
        <h1>Control room unavailable.</h1>
        <p className="intro">ChatPilot could not verify access. Try again in a moment.</p>
        <button className="quiet-button platform-back-button" onClick={() => void verifyAccess()}>Retry</button>
      </section>}
      {access === "allowed" && <PlatformControlRoom />}
      <footer>Application-owner billing controls | <a href="/privacy">Privacy policy</a></footer>
    </main>
  );
}
