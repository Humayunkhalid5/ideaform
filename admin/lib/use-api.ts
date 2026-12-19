"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { request } from "@/lib/api";

/** GET a path; ``null`` path skips. ``pollMs`` refreshes quietly in the background. */
export function useApi<T>(path: string | null, pollMs?: number) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(Boolean(path));
  const version = useRef(0);

  const load = useCallback(
    async (quiet = false) => {
      if (!path) return;
      const mine = ++version.current;
      if (!quiet) setLoading(true);
      try {
        const result = await request<T>(path);
        if (mine === version.current) {
          setData(result);
          setError(null);
        }
      } catch (err) {
        if (mine === version.current && !quiet) setError(err instanceof Error ? err.message : "Request failed.");
      } finally {
        if (mine === version.current) setLoading(false);
      }
    },
    [path],
  );

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    if (!pollMs || !path) return;
    const id = setInterval(() => {
      if (document.visibilityState === "visible") void load(true);
    }, pollMs);
    return () => clearInterval(id);
  }, [load, pollMs, path]);

  return { data, error, loading, reload: () => load(true), setData };
}
