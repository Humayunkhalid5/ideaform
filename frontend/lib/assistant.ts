// Client for the project assistant (POST /projects/{id}/assistant): short answers about the
// signed-in owner's own project, built from its understanding, research and analysis run.

import { API_URL, ApiError, getToken } from "./api";

export type AssistantProgress = {
  state: "not_started" | "running" | "finished" | "stopped" | "failed";
  steps_done?: string[];
  steps_running?: string[];
  steps_failed?: string[];
  steps_left?: string[];
  elapsed_seconds?: number;
  remaining_seconds?: number;
  total_seconds?: number;
  stopped_reason?: string;
  estimate: string | null;
};

export type AssistantTurn = { role: "user" | "assistant"; content: string };

export type AssistantAnswer = {
  answer: string;
  provider: string;
  model: string;
  tokens: number;
  progress: AssistantProgress;
};

async function call<T>(path: string, init: RequestInit = {}): Promise<T> {
  const token = getToken();
  if (!token) throw new ApiError("Not signed in", 401);
  let response: Response;
  try {
    response = await fetch(`${API_URL}${path}`, {
      ...init,
      headers: { "Content-Type": "application/json", Authorization: `Bearer ${token}` },
      cache: "no-store",
    });
  } catch {
    throw new ApiError("Cannot reach the IdeaForm API.", 0);
  }
  const body = await response.json().catch(() => null);
  if (!response.ok) {
    const detail = body && typeof body.detail === "string" ? body.detail : `HTTP ${response.status}`;
    throw new ApiError(detail, response.status);
  }
  return body as T;
}

export const assistantApi = {
  progress: (projectId: string) => call<AssistantProgress>(`/projects/${projectId}/assistant/progress`),
  ask: (projectId: string, question: string, history: AssistantTurn[]) =>
    call<AssistantAnswer>(`/projects/${projectId}/assistant`, {
      method: "POST",
      body: JSON.stringify({ question, history: history.slice(-6) }),
    }),
};

const PROJECT_PATH = /^\/projects\/([0-9a-f-]{36})(?:\/|$)/i;

/** The project id of the page being viewed, or null outside a project. */
export function projectIdFromPath(pathname: string | null): string | null {
  return pathname?.match(PROJECT_PATH)?.[1] ?? null;
}
