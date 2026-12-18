import { useEffect, useState, type FormEvent } from "react";
import { ApiError, api } from "../lib/api";

type Mode = "login" | "signup" | "forgot" | "reset";
type Props = {
  onAuthenticated: () => void;
  initialResetToken?: string;
  adminOnly?: boolean;
  shopifyEmbedded?: boolean;
};

export default function AuthForm({
  onAuthenticated,
  initialResetToken = "",
  adminOnly = false,
  shopifyEmbedded = false,
}: Props) {
  const [mode, setMode] = useState<Mode>(
    initialResetToken ? "reset" : adminOnly || shopifyEmbedded ? "login" : "signup",
  );
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [resetToken, setResetToken] = useState(initialResetToken);
  const [name, setName] = useState("");
  const [workspaceName, setWorkspaceName] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [loading, setLoading] = useState(false);
  const [recoveryEnabled, setRecoveryEnabled] = useState(false);
  const [resetExpiryMinutes, setResetExpiryMinutes] = useState(30);
  const [workspaceOptions, setWorkspaceOptions] = useState<Array<{ id: string; name: string }>>([]);
  const [workspaceId, setWorkspaceId] = useState("");

  useEffect(() => {
    api<{ enabled: boolean; expires_in_minutes: number }>("/api/auth/password-reset/config")
      .then(({ enabled, expires_in_minutes }) => {
        setRecoveryEnabled(enabled);
        setResetExpiryMinutes(expires_in_minutes);
      })
      .catch(() => setRecoveryEnabled(false));
  }, []);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    setNotice("");
    setLoading(true);
    try {
      if (mode === "forgot") {
        if (!recoveryEnabled) {
          setError("Password reset email isn’t configured, so your request was not sent. Contact your administrator.");
          return;
        }
        const result = await api<{ message: string }>("/api/auth/password-reset/request", {
          method: "POST", body: JSON.stringify({ email }),
        });
        setNotice(result.message);
      } else if (mode === "reset") {
        const result = await api<{ message: string }>("/api/auth/password-reset/complete", {
          method: "POST", body: JSON.stringify({ token: resetToken, new_password: password }),
        });
        setPassword("");
        setResetToken("");
        setMode("login");
        setNotice(result.message);
        if (!shopifyEmbedded) window.history.replaceState({}, "", "/");
      } else if (shopifyEmbedded && mode === "signup") {
        await api("/api/auth/signup", {
          method: "POST",
          body: JSON.stringify({ email, password, name, workspace_name: workspaceName || "My workspace" }),
        });
        await api("/api/shopify/embedded/link", {
          method: "POST", body: JSON.stringify({ email, password }),
        });
        onAuthenticated();
      } else if (shopifyEmbedded) {
        const result = await api<{ linked: boolean; workspaces?: Array<{ id: string; name: string }> }>(
          "/api/shopify/embedded/link",
          {
            method: "POST",
            body: JSON.stringify({ email, password, ...(workspaceId ? { workspace_id: workspaceId } : {}) }),
          },
        );
        if (result.linked) onAuthenticated();
        else {
          setWorkspaceOptions(result.workspaces ?? []);
          setWorkspaceId(result.workspaces?.[0]?.id ?? "");
          setNotice("Select the workspace that should own this Shopify store.");
        }
      } else {
        const endpoint = mode === "signup" ? "/api/auth/signup" : "/api/auth/login";
        const payload = mode === "signup"
          ? { email, password, name, workspace_name: workspaceName || "My workspace" }
          : { email, password };
        await api(endpoint, { method: "POST", body: JSON.stringify(payload) });
        onAuthenticated();
      }
    } catch (reason) {
      setError(reason instanceof ApiError ? reason.message : "Unable to connect. Check that the API is running.");
    } finally {
      setLoading(false);
    }
  }

  function changeMode(next: Mode) {
    setMode(next);
    setError("");
    setNotice("");
    setWorkspaceOptions([]);
    setWorkspaceId("");
    if (next === "login" && !shopifyEmbedded) {
      window.history.replaceState({}, "", adminOnly ? "/adminpanel" : "/");
    }
  }

  return (
    <section className="auth-card" aria-labelledby="auth-title">
      {(mode === "login" || mode === "signup") && !adminOnly ? <div className="auth-switch" role="tablist" aria-label="Account access">
        <button type="button" role="tab" aria-selected={mode === "signup"} onClick={() => changeMode("signup")}>Create account</button>
        <button type="button" role="tab" aria-selected={mode === "login"} onClick={() => changeMode("login")}>Sign in</button>
      </div> : <button className="auth-back" type="button" onClick={() => changeMode("login")}>← Back to sign in</button>}
      <h2 id="auth-title">{shopifyEmbedded && mode === "login" ? "Link your ChatPilot account" : mode === "signup" ? "Start your workspace" : mode === "login" ? "Welcome back" : mode === "forgot" ? "Reset your password" : "Choose a new password"}</h2>
      <p className="auth-hint">{shopifyEmbedded && mode === "login" ? "Sign in with your ChatPilot account. Choose a workspace you own to connect this store; existing workspace members can link after the owner connects it." : shopifyEmbedded && mode === "signup" ? "Create the workspace that will own this Shopify store connection." : mode === "signup" ? "Your support knowledge stays private to your workspace." : mode === "login" ? "Sign in to continue to your support inbox." : mode === "forgot" ? "Enter your account email to request a reset link." : `This single-use reset link expires in ${resetExpiryMinutes} minutes.`}</p>
      {mode === "forgot" && !recoveryEnabled && <p className="auth-warning" role="status">Password reset email isn’t configured yet. You can submit your email, but we can’t send a reset link until the administrator sets it up.</p>}
      <form onSubmit={submit}>
        {mode === "signup" && <>
          <label>Your name<input autoComplete="name" value={name} onChange={(event) => setName(event.target.value)} required maxLength={120} /></label>
          <label>Workspace name<input value={workspaceName} onChange={(event) => setWorkspaceName(event.target.value)} maxLength={120} placeholder="My shop" /></label>
        </>}
        {shopifyEmbedded && workspaceOptions.length > 0 && <label>Workspace to connect<select value={workspaceId} onChange={(event) => setWorkspaceId(event.target.value)} required>
          {workspaceOptions.map((workspace) => <option key={workspace.id} value={workspace.id}>{workspace.name}</option>)}
        </select></label>}
        {mode !== "reset" && <div className="auth-email-field"><label>Email<input type="email" autoComplete="email" value={email} onChange={(event) => setEmail(event.target.value)} required maxLength={320} /></label></div>}
        {mode === "reset" && <label>Reset token<input value={resetToken} onChange={(event) => setResetToken(event.target.value)} required minLength={20} maxLength={128} /></label>}
        {mode !== "forgot" && <label>{mode === "reset" ? "New password" : "Password"}<input type="password" autoComplete={mode === "login" ? "current-password" : "new-password"} value={password} onChange={(event) => setPassword(event.target.value)} required minLength={mode === "login" ? 1 : 12} maxLength={128} /></label>}
        {mode === "signup" && <p className="auth-footnote">Use at least 12 characters.</p>}
        {error && <p className="form-error" role="alert">{error}</p>}
        {notice && <p className="auth-notice" role="status">{notice}</p>}
        <button className="primary-button" type="submit" disabled={loading}>{loading ? "Please wait…" : shopifyEmbedded && mode === "login" ? "Link account" : mode === "signup" ? "Create workspace" : mode === "login" ? "Sign in" : mode === "forgot" ? "Send reset link" : "Reset password"}</button>
        {mode === "login" && <button className="auth-inline-link" type="button" onClick={() => changeMode("forgot")}>Forgot password?</button>}
      </form>
      {(mode === "signup" || mode === "login") && <p className="auth-footnote">Replies are drafts. A person reviews before anything is sent.</p>}
    </section>
  );
}
