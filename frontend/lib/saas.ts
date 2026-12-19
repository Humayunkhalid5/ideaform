/**
 * Account, support and platform calls of the product API (plans and limits, help tickets,
 * announcements, data export, account deletion, password reset, read-only support view).
 * Kept apart from lib/api.ts; uses the same token and base URL.
 */
import { API_URL, ApiError, getToken, setToken } from "./api";
import type { User } from "./types";

export type Limits = {
  plan: { key: string; name: string } | null;
  daily_token_limit: number;
  tokens_today: number;
  max_runs_per_month: number | null;
  runs_this_month: number;
  max_projects: number | null;
  projects: number;
};

export type Me = User & {
  status: "active" | "suspended" | "pending_deletion" | "deleted";
  email_verified: boolean;
  limits: Limits | null;
  impersonated: boolean;
};

export type UsageDay = { day: string; tokens: number; runs: number; research_pages: number };

export type TicketCategory = "Account" | "Billing" | "Bug" | "Analysis quality" | "Data and privacy" | "Other";
export const TICKET_CATEGORIES: TicketCategory[] = ["Account", "Billing", "Bug", "Analysis quality", "Data and privacy", "Other"];

export type Ticket = {
  id: string;
  number: number;
  subject: string;
  category: string;
  status: "open" | "pending" | "on_hold" | "resolved" | "closed";
  project_id: string | null;
  satisfaction: number | null;
  created_at: string;
  updated_at: string;
};

/** How a ticket's state reads to its customer. */
export const TICKET_STATUS: Record<Ticket["status"], { label: string; tone: "primary" | "warning" | "neutral" | "success" }> = {
  open: { label: "Waiting for support", tone: "primary" },
  pending: { label: "Waiting for you", tone: "warning" },
  on_hold: { label: "On hold", tone: "neutral" },
  resolved: { label: "Solved", tone: "success" },
  closed: { label: "Closed", tone: "neutral" },
};

export type TicketMessage = { id: string; author_type: "user" | "admin" | "system"; body: string; created_at: string };
export type TicketDetail = Ticket & { messages: TicketMessage[] };

export type Announcement = { id: string; title: string; body: string; level: "info" | "warning" | "critical" };

export type PublicConfig = {
  signup_mode?: "open" | "invite_only" | "closed";
  feature_flags?: Record<string, boolean>;
  [key: string]: unknown;
};

export type DataRequest = {
  id: string;
  type: "export" | "deletion";
  status: "pending" | "processing" | "completed" | "failed" | "expired";
  created_at: string;
  completed_at: string | null;
  expires_at: string | null;
};

/** An API error that also carries the account and maintenance signals the backend sends. */
export class AccountError extends ApiError {
  accountStatus: string | null;
  maintenance: boolean;

  constructor(message: string, status: number, accountStatus: string | null, maintenance: boolean) {
    super(message, status);
    this.accountStatus = accountStatus;
    this.maintenance = maintenance;
  }
}

function detail(body: unknown, status: number): string {
  const d = body && typeof body === "object" ? (body as { detail?: unknown }).detail : null;
  if (typeof d === "string") return d;
  if (Array.isArray(d) && d[0]?.msg) return String(d[0].msg);
  return `Request failed (HTTP ${status}).`;
}

async function call<T>(path: string, init: RequestInit & { json?: unknown } = {}): Promise<T> {
  const { json, ...rest } = init;
  const headers: Record<string, string> = { ...((rest.headers as Record<string, string>) ?? {}) };
  if (json !== undefined) headers["Content-Type"] = "application/json";
  const token = getToken();
  if (token) headers.Authorization = `Bearer ${token}`;
  let response: Response;
  try {
    response = await fetch(`${API_URL}${path}`, {
      ...rest,
      headers,
      body: json !== undefined ? JSON.stringify(json) : rest.body,
      cache: "no-store",
    });
  } catch {
    throw new ApiError("Cannot reach the IdeaForm API. Is the backend running on port 8000?", 0);
  }
  if (response.status === 204) return undefined as T;
  const body = await response.json().catch(() => null);
  if (!response.ok) {
    throw new AccountError(
      detail(body, response.status),
      response.status,
      response.headers.get("X-Account-Status"),
      response.headers.get("X-Maintenance") === "true",
    );
  }
  return body as T;
}

/** True while the signed-in session is a support agent's read-only view. */
const IMPERSONATION_KEY = "ideaform_impersonation";

export function startImpersonation(token: string): void {
  setToken(token);
  window.sessionStorage.setItem(IMPERSONATION_KEY, "1");
}

export function endImpersonation(): void {
  window.sessionStorage.removeItem(IMPERSONATION_KEY);
}

export const saas = {
  me: () => call<Me>("/auth/me"),
  config: () => call<PublicConfig>("/platform/config"),
  announcements: () => call<Announcement[]>("/platform/announcements"),

  usage: (days = 30) => call<{ limits: Limits; days: UsageDay[] }>(`/account/usage?days=${days}`),
  dataRequests: () => call<DataRequest[]>("/account/data-requests"),
  requestExport: () => call<DataRequest>("/account/data-export", { method: "POST" }),
  deleteAccount: (password: string) =>
    call<{ status: string; purge_after: string }>("/account/delete", { method: "POST", json: { password, confirm: "DELETE" } }),
  async downloadExport(id: string): Promise<void> {
    const response = await fetch(`${API_URL}/account/data-requests/${id}/download`, {
      headers: { Authorization: `Bearer ${getToken() ?? ""}` },
    });
    if (!response.ok) {
      const body = await response.json().catch(() => null);
      throw new ApiError(detail(body, response.status), response.status);
    }
    const url = URL.createObjectURL(await response.blob());
    const a = document.createElement("a");
    a.href = url;
    a.download = "ideaform-data-export.zip";
    a.click();
    URL.revokeObjectURL(url);
  },

  tickets: () => call<Ticket[]>("/support/tickets"),
  ticket: (id: string) => call<TicketDetail>(`/support/tickets/${id}`),
  createTicket: (payload: { subject: string; category: TicketCategory; body: string; project_id?: string | null }) =>
    call<TicketDetail>("/support/tickets", { method: "POST", json: payload }),
  reply: (id: string, body: string) => call<TicketDetail>(`/support/tickets/${id}/messages`, { method: "POST", json: { body } }),
  resolve: (id: string) => call<Ticket>(`/support/tickets/${id}/resolve`, { method: "POST" }),
  rate: (id: string, satisfaction: number) =>
    call<Ticket>(`/support/tickets/${id}/rating`, { method: "POST", json: { satisfaction } }),

  requestPasswordReset: (email: string) => call<{ ok: boolean }>("/auth/password-reset", { method: "POST", json: { email } }),
  confirmPasswordReset: (token: string, password: string) =>
    call<{ ok: boolean }>("/auth/password-reset/confirm", { method: "POST", json: { token, password } }),
};
