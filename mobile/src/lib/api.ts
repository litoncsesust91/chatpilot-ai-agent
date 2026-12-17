import Constants from "expo-constants";

export class ApiError extends Error {
  constructor(
    message: string,
    public readonly status: number,
    public readonly code: string,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

const configuredUrl = Constants.expoConfig?.extra?.apiUrl;
const apiBaseUrl = typeof configuredUrl === "string" ? configuredUrl.replace(/\/$/, "") : "";

export async function api<T>(
  path: string,
  token?: string | null,
  init: RequestInit = {},
): Promise<T> {
  if (!apiBaseUrl || !apiBaseUrl.startsWith("https://")) {
    throw new ApiError("The secure API address is not configured.", 0, "api_not_configured");
  }

  const headers = new Headers(init.headers);
  if (init.body && !headers.has("Content-Type")) headers.set("Content-Type", "application/json");
  if (token) headers.set("Authorization", `Bearer ${token}`);

  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 75_000);
  try {
    const response = await fetch(`${apiBaseUrl}${path}`, {
      ...init,
      headers,
      signal: controller.signal,
    });
    if (!response.ok) {
      const body: unknown = await response.json().catch(() => null);
      const detail = body as { error?: { code?: string; message?: string } } | null;
      throw new ApiError(
        detail?.error?.message ?? "The request could not be completed.",
        response.status,
        detail?.error?.code ?? "request_error",
      );
    }
    return response.status === 204 ? (undefined as T) : ((await response.json()) as T);
  } catch (error) {
    if (error instanceof ApiError) throw error;
    if (controller.signal.aborted) {
      throw new ApiError("The server took too long to respond. Try again.", 0, "request_timeout");
    }
    throw new ApiError("Could not reach ChatPilot. Check your connection and try again.", 0, "network_error");
  } finally {
    clearTimeout(timeout);
  }
}

export type User = { id: string; email: string; name: string };
export type Workspace = {
  id: string;
  name: string;
  role: string;
  tone_preset: string;
  order_verification_method: "phone" | "email";
  auto_ack_use_defaults: boolean;
  auto_ack_enabled: boolean;
  auto_ack_delay_seconds: number;
  auto_ack_message: string;
};
export type AiRun = {
  id: string;
  model: string;
  status: string;
  prompt_tokens: number | null;
  completion_tokens: number | null;
  cost_usd: number | null;
  latency_ms: number | null;
  created_at: string;
};
export type Usage = {
  drafts_used: number;
  drafts_reserved: number;
  draft_limit: number;
  period_start: string;
  recent_runs: AiRun[];
  value_metrics: {
    approved_ai_replies: number;
    helpful_drafts: number;
    unhelpful_drafts: number;
    email_conversations: number;
  };
};
export type Profile = {
  user: User;
  workspace: Workspace;
  plan: string;
  usage: Usage;
  platform_admin: boolean;
};

export type FAQ = {
  id: string;
  question: string;
  answer: string;
  tags: string[];
  created_at: string;
  updated_at: string;
};

export type ConversationSummary = {
  id: string;
  customer_name: string;
  subject: string;
  status: string;
  channel: string;
  created_at: string;
  latest_message: string | null;
};

export type ConversationMessage = {
  id: string;
  role: string;
  content: string;
  status: string;
  delivery_error_code: string | null;
  citations: { faq_id: string; question: string; source?: string }[];
  feedback?: string | null;
  created_at: string;
};

export type ConversationDetail = {
  id: string;
  customer_name: string;
  customer_email: string | null;
  channel: string;
  subject: string;
  status: string;
  messages: ConversationMessage[];
};

