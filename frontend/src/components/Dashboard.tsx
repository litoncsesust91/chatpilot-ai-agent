import { useEffect, useState } from "react";
import { ApiError, api } from "../lib/api";
import FaqsPage from "./FaqsPage";
import InboxPage from "./InboxPage";
import PlatformControlRoom from "./PlatformControlRoom";
import SettingsPage from "./SettingsPage";

type MeResponse = {
  user: { id: string; email: string; name: string };
  workspace: { id: string; name: string; role: string; tone_preset: string; order_verification_method: "phone" | "email"; auto_ack_use_defaults: boolean; auto_ack_enabled: boolean; auto_ack_delay_seconds: number; auto_ack_message: string };
  plan: string;
  platform_admin: boolean;
  usage: { drafts_used: number; drafts_reserved?: number; draft_limit: number; recent_runs?: { id: string; model: string; status: string; prompt_tokens: number | null; completion_tokens: number | null; cost_usd: number | null; latency_ms: number | null; created_at: string }[] };
};

type Props = { onLogout: () => void };

export default function Dashboard({ onLogout }: Props) {
  const [data, setData] = useState<MeResponse | null>(null);
  const [error, setError] = useState("");
  const [activeTab, setActiveTab] = useState<"inbox" | "knowledge" | "settings" | "platform">(() => window.location.pathname === "/adminpanel" ? "platform" : (new URLSearchParams(window.location.search).has("billing") || new URLSearchParams(window.location.search).has("shopify_connection")) ? "settings" : "inbox");
  useEffect(() => {
    api<MeResponse>("/api/auth/me").then((response) => { setData(response); }).catch((reason: unknown) => {
      setError(reason instanceof ApiError ? reason.message : "Could not load your workspace.");
    });
  }, [activeTab]);

  function selectTab(tab: "inbox" | "knowledge" | "settings" | "platform") {
    setActiveTab(tab);
    const target = tab === "platform" ? "/adminpanel" : "/";
    if (window.location.pathname !== target) window.history.pushState({}, "", target);
  }

  async function logout() {
    try { await api("/api/auth/logout", { method: "POST" }); onLogout(); }
    catch (reason) { setError(reason instanceof ApiError ? reason.message : "Could not sign out."); }
  }

  return (
    <section className="app-shell">
      <aside className="app-sidebar">
        <div className="sidebar-workspace"><span className="workspace-avatar">{data?.workspace.name.slice(0, 1).toUpperCase() ?? "C"}</span><div><strong>{data?.workspace.name ?? "Workspace"}</strong><small>{data?.plan ?? "Free"} plan</small></div></div>
        <nav aria-label="Workspace navigation">
          <button className={activeTab === "inbox" ? "selected" : ""} onClick={() => selectTab("inbox")}><span>▤</span> Inbox</button>
          <button className={activeTab === "knowledge" ? "selected" : ""} onClick={() => selectTab("knowledge")}><span>◈</span> Knowledge</button>
          <button className={activeTab === "settings" ? "selected" : ""} onClick={() => selectTab("settings")}><span>⚙</span> Settings</button>
          {data?.platform_admin && <button className={activeTab === "platform" ? "selected" : ""} onClick={() => selectTab("platform")}><span>¤</span> Control room</button>}
        </nav>
        <div className="sidebar-bottom"><span className="user-avatar">{data?.user.name.slice(0, 1).toUpperCase() ?? "U"}</span><div><strong>{data?.user.name ?? "Loading"}</strong><small>{data?.user.email}</small></div><button className="signout-icon" aria-label="Sign out" onClick={() => void logout()}>↪</button></div>
      </aside>
      <main className="app-main">
        {error && <p className="form-error" role="alert">{error}</p>}
        {activeTab === "inbox" && <InboxPage />}
        {activeTab === "knowledge" && <FaqsPage />}
        {activeTab === "settings" && data && <SettingsPage workspace={data.workspace} plan={data.plan} usage={data.usage} />}
        {activeTab === "platform" && data?.platform_admin && <PlatformControlRoom />}
      </main>
    </section>
  );
}
