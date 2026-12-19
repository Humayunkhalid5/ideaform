export type RoleRef = { id: string; key: string; name: string };

export type Admin = {
  id: string;
  email: string;
  full_name: string | null;
  status: "invited" | "active" | "disabled";
  totp_enabled: boolean;
  last_login_at: string | null;
  created_at: string | null;
  roles: RoleRef[];
  permissions?: string[];
};

export type UserRow = {
  id: string;
  email: string;
  full_name: string | null;
  status: "active" | "suspended" | "pending_deletion" | "deleted";
  plan: { id: string; key: string; name: string } | null;
  created_at: string;
  last_login_at: string | null;
  last_seen_at: string | null;
  email_verified: boolean;
  projects?: number;
};

export type Limits = {
  plan: { key: string; name: string } | null;
  daily_token_limit: number;
  tokens_today: number;
  max_runs_per_month: number | null;
  runs_this_month: number;
  max_projects: number | null;
  projects: number;
};

export type UserDetail = UserRow & {
  daily_token_limit: number | null;
  suspended_reason: string | null;
  deleted_at: string | null;
  limits: Limits;
  open_tickets: number;
  failed_runs: number;
  subscription: Record<string, unknown> | null;
};

export type UsageDay = { day: string; tokens: number; tokens_in: number; tokens_out: number; runs: number; research_pages: number };

export type Run = {
  id: string;
  project_id: string;
  agent_name: string;
  status: string;
  tokens: number;
  model_name: string | null;
  error_message: string | null;
  duration_seconds: number | null;
  started_at: string | null;
  finished_at: string | null;
  user_email?: string;
  project_title?: string;
};

export type Ticket = {
  id: string;
  number: number;
  user_id: string | null;
  subject: string;
  category: string;
  priority: "urgent" | "high" | "normal" | "low";
  status: "open" | "pending" | "on_hold" | "resolved" | "closed";
  assignee_id: string | null;
  project_id: string | null;
  channel: string;
  sla_due_at: string | null;
  first_response_at: string | null;
  resolved_at: string | null;
  satisfaction: number | null;
  created_at: string;
  updated_at: string;
  user_email: string | null;
  assignee: string | null;
  sla_breached: boolean;
};

export type TicketMessage = {
  id: string;
  author_type: "user" | "admin" | "system";
  author_id: string | null;
  author: string | null;
  body: string;
  is_internal_note: boolean;
  created_at: string;
};

export type TicketDetail = Ticket & {
  messages: TicketMessage[];
  context: {
    user?: { id: string; email: string; full_name: string | null; status: string; created_at: string };
    plan?: { key: string; name: string } | null;
    recent_runs?: { id: string; agent_name: string; status: string; project_title: string; error_message: string | null; started_at: string | null }[];
  };
};

export type Plan = {
  id: string;
  key: string;
  name: string;
  price_cents: number;
  currency: string;
  interval: "month" | "year" | "none";
  daily_token_limit: number | null;
  max_projects: number | null;
  max_runs_per_month: number | null;
  features: Record<string, unknown>;
  is_active: boolean;
  users: number;
};

export type Role = {
  id: string;
  key: string;
  name: string;
  description: string | null;
  is_system: boolean;
  editable: boolean;
  permissions: string[];
  members: number;
};

export type PermissionDef = { key: string; area: string; description: string | null };

export type AuditRow = {
  id: string;
  actor_type: string;
  actor_id: string | null;
  actor_email: string | null;
  action: string;
  target_type: string | null;
  target_id: string | null;
  reason: string | null;
  ip: string | null;
  before: Record<string, unknown> | null;
  after: Record<string, unknown> | null;
  created_at: string;
};
