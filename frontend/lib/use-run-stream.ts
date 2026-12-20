"use client";

import { useEffect, useRef, useState } from "react";

import { API_URL, api, getToken } from "@/lib/api";
import type { AnalysisStep, TrackedRun } from "@/lib/types";

/** One live event from `GET /runs/{id}/stream` (backend: app/services/run_events.py). */
export interface RunEvent {
  run_id: string;
  phase: "understand" | "research" | "evaluate" | "blueprint" | "run";
  step: string;
  status: "running" | "completed" | "failed" | "skipped";
  progress_pct: number;
  message: string;
  partial_payload: {
    understanding?: RunUnderstanding;
    sources_count?: number;
    by_publisher?: Record<string, number>;
    verified_items?: RunSource[];
    overall_score?: number | null;
    preliminary?: boolean;
    artifacts?: string[];
  };
  elapsed_ms: number;
  /** client-side: when the event arrived */
  at: number;
}

export interface RunSource {
  id: string;
  title: string;
  url: string | null;
  publisher: string;
  verified: boolean;
}

export interface RunUnderstanding {
  category: string | null;
  problem: string;
  location: string | null;
  target_users: string[];
  key_features: string[];
  requirements: number;
  assumptions: string[];
}

/** The whole run as the stream last saw it. */
export interface RunSnapshot {
  run_id: string;
  agent_name: string;
  status: "queued" | "running" | "succeeded" | "failed" | "cancelled";
  error: string | null;
  started_at: string | null;
  finished_at: string | null;
  steps: AnalysisStep[];
  depth: string | null;
  tokens: number | null;
  notices: string[];
  errors?: string[];
  low_confidence?: string[];
  stopped?: string | null;
  seconds?: number | null;
  overall_score?: number | null;
  progress_pct: number;
  understanding?: RunUnderstanding;
  research?: {
    sources_count: number;
    verified_count: number;
    by_publisher: Record<string, number>;
    items: RunSource[];
  };
  evaluation?: { overall_score: number | null; preliminary: boolean };
  artifacts?: string[];
}

export type StreamMode = "connecting" | "live" | "polling" | "closed";

const TERMINAL = new Set(["succeeded", "failed", "cancelled"]);
const POLL_MS = 2500;
const MAX_EVENTS = 80;

function fromTrackedRun(run: TrackedRun): RunSnapshot {
  const output = (run.output ?? {}) as {
    steps?: AnalysisStep[]; depth?: string; tokens?: number; notices?: string[]; errors?: string[];
    low_confidence?: string[]; stopped?: string | null; seconds?: number; overall_score?: number | null;
  };
  const steps = output.steps ?? [];
  const done = steps.filter((s) => s.status === "succeeded" || s.status === "failed").length;
  return {
    run_id: run.id,
    agent_name: run.agent_name,
    status: run.status as RunSnapshot["status"],
    error: run.error_message ?? null,
    started_at: run.started_at ?? null,
    finished_at: run.finished_at ?? null,
    steps,
    depth: output.depth ?? null,
    tokens: output.tokens ?? null,
    notices: output.notices ?? [],
    errors: output.errors ?? [],
    low_confidence: output.low_confidence ?? [],
    stopped: output.stopped ?? null,
    seconds: output.seconds ?? run.duration_seconds ?? null,
    overall_score: output.overall_score ?? null,
    progress_pct: run.status === "succeeded" ? 100 : Math.max(2, Math.round((done / 12) * 100)),
  };
}

/** Events a client can still tell from two polled snapshots (no research detail). */
function diffSteps(prev: RunSnapshot | null, cur: RunSnapshot): RunEvent[] {
  const before = new Map((prev?.steps ?? []).map((s) => [s.step, s.status]));
  const out: RunEvent[] = [];
  for (const s of cur.steps) {
    if (before.get(s.step) === s.status) continue;
    const status = s.status === "succeeded" ? "completed" : s.status === "running" ? "running" : s.status;
    out.push({
      run_id: cur.run_id,
      phase: "run",
      step: s.step,
      status: status as RunEvent["status"],
      progress_pct: cur.progress_pct,
      message:
        status === "completed"
          ? `${s.label} done${s.seconds != null ? ` in ${s.seconds} s` : ""}.`
          : status === "failed"
            ? `${s.label} failed${s.error ? `: ${s.error}` : "."}`
            : status === "skipped"
              ? `${s.label} skipped.`
              : `${s.label} is running.`,
      partial_payload: {},
      elapsed_ms: 0,
      at: Date.now(),
    });
  }
  return out;
}

/** Parse `text/event-stream` blocks; returns the unparsed rest. */
function parseBlocks(buffer: string, onEvent: (name: string, data: unknown) => void): string {
  const blocks = buffer.split(/\r?\n\r?\n/);
  const rest = blocks.pop() ?? "";
  for (const block of blocks) {
    let name = "message";
    const data: string[] = [];
    for (const line of block.split(/\r?\n/)) {
      if (line.startsWith("event:")) name = line.slice(6).trim();
      else if (line.startsWith("data:")) data.push(line.slice(5).trimStart());
    }
    if (!data.length) continue;
    try {
      onEvent(name, JSON.parse(data.join("\n")));
    } catch {
      // a malformed block is skipped; the next snapshot carries the full state anyway
    }
  }
  return rest;
}

/**
 * Live state of a run. Reads the Server-Sent Events stream with `fetch` (an `EventSource`
 * cannot send the Authorization header, and a token in the URL would end up in server logs).
 * If the stream cannot be opened or drops, it polls `GET /runs/{id}` and keeps trying to
 * reconnect, so the page never goes stale.
 */
export function useRunStream(runId: string | null) {
  const [snapshot, setSnapshot] = useState<RunSnapshot | null>(null);
  const [events, setEvents] = useState<RunEvent[]>([]);
  const [mode, setMode] = useState<StreamMode>("connecting");
  const [error, setError] = useState<string | null>(null);
  const [lastBeat, setLastBeat] = useState<number | null>(null);
  const snapRef = useRef<RunSnapshot | null>(null);

  useEffect(() => {
    if (!runId) return;
    let stopped = false;
    let controller: AbortController | null = null;
    let pollTimer: ReturnType<typeof setTimeout> | undefined;
    let retryTimer: ReturnType<typeof setTimeout> | undefined;
    let failures = 0;
    snapRef.current = null;
    setSnapshot(null);
    setEvents([]);
    setMode("connecting");

    const push = (items: RunEvent[]) => {
      if (!items.length) return;
      setEvents((prev) => {
        const seen = new Set(prev.map((e) => `${e.step}|${e.status}|${e.message}`));
        const fresh = items.filter((e) => !seen.has(`${e.step}|${e.status}|${e.message}`));
        return fresh.length ? [...prev, ...fresh].slice(-MAX_EVENTS) : prev;
      });
    };
    const apply = (snap: RunSnapshot) => {
      snapRef.current = snap;
      setSnapshot(snap);
    };
    const finished = () => TERMINAL.has(snapRef.current?.status ?? "");

    const poll = async () => {
      if (stopped || finished()) return;
      try {
        const run = await api.trackedRun(runId);
        const snap = fromTrackedRun(run);
        const prev = snapRef.current;
        // keep the richer details the stream sent until it is back
        apply({ ...snap, understanding: prev?.understanding, research: prev?.research, evaluation: prev?.evaluation,
          artifacts: prev?.artifacts });
        push(diffSteps(prev, snap));
        setError(null);
      } catch (err) {
        setError(err instanceof Error ? err.message : "Could not read the run.");
      }
      if (!stopped && !finished()) pollTimer = setTimeout(poll, POLL_MS);
    };

    const connect = async () => {
      if (stopped || finished()) return;
      controller = new AbortController();
      const token = getToken();
      let ended = false;
      try {
        const response = await fetch(`${API_URL}/runs/${runId}/stream`, {
          headers: { Accept: "text/event-stream", ...(token ? { Authorization: `Bearer ${token}` } : {}) },
          cache: "no-store",
          signal: controller.signal,
        });
        if (!response.ok || !response.body) throw new Error(`HTTP ${response.status}`);
        failures = 0;
        clearTimeout(pollTimer);
        setMode("live");
        setError(null);
        const reader = response.body.getReader();
        const decoder = new TextDecoder();
        let buffer = "";
        for (;;) {
          const { value, done } = await reader.read();
          if (done) break;
          buffer = parseBlocks(buffer + decoder.decode(value, { stream: true }), (name, data) => {
            if (name === "progress") push([{ ...(data as RunEvent), at: Date.now() }]);
            else if (name === "snapshot") apply(data as RunSnapshot);
            else if (name === "heartbeat") setLastBeat(Date.now());
            else if (name === "end") ended = true;
          });
        }
      } catch (err) {
        if (stopped || (err instanceof DOMException && err.name === "AbortError")) return;
        failures += 1;
      }
      if (stopped) return;
      if (ended || finished()) {
        setMode("closed");
        return;
      }
      // dropped or never opened: poll meanwhile, then try the stream again with a growing pause
      setMode("polling");
      clearTimeout(pollTimer);
      void poll();
      retryTimer = setTimeout(connect, Math.min(30_000, 2_000 * 2 ** Math.min(failures, 4)));
    };

    void connect();
    return () => {
      stopped = true;
      controller?.abort();
      clearTimeout(pollTimer);
      clearTimeout(retryTimer);
    };
  }, [runId]);

  return { snapshot, events, mode, error, lastBeat };
}
