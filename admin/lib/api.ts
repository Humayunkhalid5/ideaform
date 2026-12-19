/** Admin API client: cookies (credentials: include), the CSRF header on every write, one
 * silent refresh on 401, and a re-authentication prompt when the API asks for one. */

export const ADMIN_API_URL = process.env.NEXT_PUBLIC_ADMIN_API_URL ?? "http://localhost:8001";
const BASE = `${ADMIN_API_URL}/admin/v1`;

export class ApiError extends Error {
  status: number;
  reauth: boolean;
  constructor(message: string, status: number, reauth = false) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.reauth = reauth;
  }
}

let csrfToken: string | null = null;
export function setCsrf(token: string | null | undefined) {
  if (token) csrfToken = token;
}
function csrf(): string | null {
  if (typeof document !== "undefined") {
    const match = /(?:^|;\s*)if_admin_csrf=([^;]+)/.exec(document.cookie);
    if (match) return decodeURIComponent(match[1]);
  }
  return csrfToken;
}

/** Set by the shell: asks for a fresh authenticator code, resolves true once given. */
let reauthHandler: (() => Promise<boolean>) | null = null;
export function onReauthRequired(handler: (() => Promise<boolean>) | null) {
  reauthHandler = handler;
}

function message(body: unknown, status: number): string {
  if (body && typeof body === "object") {
    const detail = (body as { detail?: unknown }).detail;
    if (typeof detail === "string") return detail;
    if (Array.isArray(detail) && detail[0]?.msg) {
      const first = detail[0] as { msg: string; loc?: string[] };
      const field = first.loc?.filter((p) => p !== "body" && p !== "query").join(".");
      return field ? `${field}: ${first.msg}` : first.msg;
    }
  }
  return `Request failed (HTTP ${status}).`;
}

let refreshing: Promise<boolean> | null = null;
async function refresh(): Promise<boolean> {
  refreshing ??= fetch(`${BASE}/auth/refresh`, {
    method: "POST",
    credentials: "include",
    headers: { "X-CSRF-Token": csrf() ?? "" },
  })
    .then(async (r) => {
      if (!r.ok) return false;
      const body = await r.json().catch(() => null);
      setCsrf(body?.csrf_token);
      return true;
    })
    .catch(() => false)
    .finally(() => {
      setTimeout(() => (refreshing = null), 0);
    });
  return refreshing;
}

type Init = Omit<RequestInit, "body"> & { body?: unknown; retried?: boolean };

export async function request<T>(path: string, init: Init = {}): Promise<T> {
  const method = (init.method ?? "GET").toUpperCase();
  const headers: Record<string, string> = { ...((init.headers as Record<string, string>) ?? {}) };
  if (init.body !== undefined) headers["Content-Type"] = "application/json";
  if (method !== "GET") headers["X-CSRF-Token"] = csrf() ?? "";
  let response: Response;
  try {
    response = await fetch(`${BASE}${path}`, {
      ...init,
      method,
      headers,
      body: init.body === undefined ? undefined : JSON.stringify(init.body),
      credentials: "include",
      cache: "no-store",
    });
  } catch {
    throw new ApiError("Cannot reach the admin API. Is it running on port 8001?", 0);
  }
  if (response.status === 401 && !init.retried && !path.startsWith("/auth/")) {
    if (await refresh()) return request<T>(path, { ...init, retried: true });
    if (typeof window !== "undefined") {
      window.location.href = `/login?next=${encodeURIComponent(window.location.pathname)}`;
    }
  }
  const body = response.status === 204 ? null : await response.json().catch(() => null);
  if (!response.ok) {
    const reauth = response.headers.get("X-Reauth-Required") === "true";
    if (reauth && reauthHandler && !init.retried) {
      if (await reauthHandler()) return request<T>(path, { ...init, retried: true });
    }
    throw new ApiError(message(body, response.status), response.status, reauth);
  }
  return body as T;
}

/** Downloads a file (CSV, ZIP) from the admin API with the session cookie. */
export async function download(path: string, fallbackName: string): Promise<void> {
  const response = await fetch(`${BASE}${path}`, { credentials: "include" });
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    throw new ApiError(message(body, response.status), response.status);
  }
  const blob = await response.blob();
  const name = /filename="([^"]+)"/.exec(response.headers.get("Content-Disposition") ?? "")?.[1] ?? fallbackName;
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = name;
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 2000);
}

export function qs(params: Record<string, string | number | boolean | null | undefined>): string {
  const search = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v !== undefined && v !== null && v !== "") search.set(k, String(v));
  const s = search.toString();
  return s ? `?${s}` : "";
}

export type Paged<T> = { items: T[]; total: number; page: number; page_size: number };
