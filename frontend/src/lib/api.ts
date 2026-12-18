export class ApiError extends Error {
  public readonly status: number;
  public readonly code: string;

  constructor(message: string, status: number, code: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
  }
}

declare global {
  interface Window {
    shopify?: { idToken: () => Promise<string> };
  }
}

export function isShopifyEmbedded(): boolean {
  if (typeof window === "undefined" || window.self === window.top) return false;
  return new URLSearchParams(window.location.search).has("host");
}

function readCookie(name: string): string | undefined {
  return document.cookie.split("; ").find((item) => item.startsWith(`${name}=`))?.slice(name.length + 1);
}

export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  const embedded = isShopifyEmbedded();
  if (embedded) {
    if (!window.shopify?.idToken) {
      throw new ApiError("Shopify Admin authentication is unavailable. Reload the app.", 401, "shopify_bridge_unavailable");
    }
  }
  if (init.body && !headers.has("Content-Type")) headers.set("Content-Type", "application/json");
  if (["POST", "PATCH", "DELETE", "PUT"].includes((init.method ?? "GET").toUpperCase())) {
    const csrfToken = readCookie("chatpilot_csrf");
    if (csrfToken) headers.set("X-CSRF-Token", decodeURIComponent(csrfToken));
  }
  const send = async (): Promise<Response> => {
    const requestHeaders = new Headers(headers);
    if (embedded && window.shopify?.idToken) {
      requestHeaders.set("Authorization", `Bearer ${await window.shopify.idToken()}`);
    }
    return fetch(path, { ...init, headers: requestHeaders, credentials: "include" });
  };
  let response = await send();
  const replayableBody = init.body == null || typeof init.body === "string";
  if (
    embedded &&
    replayableBody &&
    response.status === 401 &&
    response.headers.get("X-Shopify-Retry-Invalid-Session-Request") === "1"
  ) {
    response = await send();
  }
  if (!response.ok) {
    const body: unknown = await response.json().catch(() => null);
    const error = body as { error?: { code?: string; message?: string } } | null;
    throw new ApiError(error?.error?.message ?? "The request could not be completed.", response.status, error?.error?.code ?? "request_error");
  }
  return response.status === 204 ? (undefined as T) : ((await response.json()) as T);
}
