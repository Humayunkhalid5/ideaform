"use client";

import { useEffect, useState } from "react";

import { API_URL } from "@/lib/api";

const EVERY_MS = 30_000;
const TIMEOUT_MS = 6_000;

type Status = { state: "checking" } | { state: "active"; ms: number } | { state: "offline" };

/** Asks the API's liveness check, now and every 30 seconds while the page is in view. */
function useAssistantStatus(): Status {
  const [status, setStatus] = useState<Status>({ state: "checking" });

  useEffect(() => {
    let alive = true;
    let timer = 0;
    let request: AbortController | null = null;

    const check = async () => {
      window.clearTimeout(timer);
      request?.abort();
      const current = new AbortController();
      request = current;
      const timeout = window.setTimeout(() => current.abort(), TIMEOUT_MS);
      const started = performance.now();
      let next: Status = { state: "offline" };
      try {
        const response = await fetch(`${API_URL}/health`, { cache: "no-store", signal: current.signal });
        if (response.ok) next = { state: "active", ms: Math.round(performance.now() - started) };
      } catch {
        // unreachable or too slow: offline
      }
      window.clearTimeout(timeout);
      if (!alive || request !== current) return; // a newer check has taken over
      setStatus(next);
      if (!document.hidden) timer = window.setTimeout(check, EVERY_MS);
    };
    const onVisibility = () => {
      if (document.hidden) window.clearTimeout(timer);
      else void check();
    };
    void check();
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      alive = false;
      window.clearTimeout(timer);
      request?.abort();
      document.removeEventListener("visibilitychange", onVisibility);
    };
  }, []);

  return status;
}

export function AssistantStatus() {
  const status = useAssistantStatus();
  const label = {
    checking: "Checking the assistant",
    active: "Assistant active",
    offline: "Assistant offline",
  }[status.state];
  const detail =
    status.state === "active"
      ? `Answered in ${status.ms} ms`
      : status.state === "offline"
        ? "Trying again shortly"
        : "One moment";

  return (
    <div className="hero-status" data-state={status.state}>
      <span className="hero-status-dot" aria-hidden="true" />
      <span className="flex flex-col">
        {/* only the state is announced, not every new response time */}
        <span role="status" className="text-[13px] font-semibold leading-tight text-ink">
          {label}
        </span>
        <span className="font-mono text-[11px] leading-snug tabular text-muted">{detail}</span>
      </span>
    </div>
  );
}
