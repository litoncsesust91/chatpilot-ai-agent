import { useState, type FormEvent } from "react";
import { ApiError, api } from "../lib/api";

type Props = { onAuthenticated: () => void };

export default function AuthForm({ onAuthenticated }: Props) {
  const [mode, setMode] = useState<"login" | "signup">("signup");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [name, setName] = useState("");
  const [workspaceName, setWorkspaceName] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    setLoading(true);
    try {
      const endpoint = mode === "signup" ? "/api/auth/signup" : "/api/auth/login";
      const payload = mode === "signup" ? { email, password, name, workspace_name: workspaceName || "My workspace" } : { email, password };
      await api(endpoint, { method: "POST", body: JSON.stringify(payload) });
      onAuthenticated();
    } catch (reason) {
      setError(reason instanceof ApiError ? reason.message : "Unable to connect. Check that the API is running.");
    } finally {
      setLoading(false);
    }
  }

  return (
    <section className="auth-card" aria-labelledby="auth-title">
      <div className="auth-switch" role="tablist" aria-label="Account access">
        <button role="tab" aria-selected={mode === "signup"} onClick={() => setMode("signup")}>Create account</button>
        <button role="tab" aria-selected={mode === "login"} onClick={() => setMode("login")}>Sign in</button>
      </div>
      <h2 id="auth-title">{mode === "signup" ? "Start your workspace" : "Welcome back"}</h2>
      <p className="auth-hint">{mode === "signup" ? "Your support knowledge stays private to your workspace." : "Sign in to continue to your support inbox."}</p>
      <form onSubmit={submit}>
        {mode === "signup" && <>
          <label>Your name<input autoComplete="name" value={name} onChange={(event) => setName(event.target.value)} required maxLength={120} /></label>
          <label>Workspace name<input value={workspaceName} onChange={(event) => setWorkspaceName(event.target.value)} maxLength={120} placeholder="My shop" /></label>
        </>}
        <label>Email<input type="email" autoComplete="email" value={email} onChange={(event) => setEmail(event.target.value)} required maxLength={320} /></label>
        <label>Password<input type="password" autoComplete={mode === "signup" ? "new-password" : "current-password"} value={password} onChange={(event) => setPassword(event.target.value)} required minLength={mode === "signup" ? 12 : 1} maxLength={128} /></label>
        {error && <p className="form-error" role="alert">{error}</p>}
        <button className="primary-button" type="submit" disabled={loading}>{loading ? "Please wait…" : mode === "signup" ? "Create workspace" : "Sign in"}</button>
      </form>
      <p className="auth-footnote">Replies are drafts. A person reviews before anything is sent.</p>
    </section>
  );
}
