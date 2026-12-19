"use client";

import { useEffect, useState } from "react";

import { request } from "@/lib/api";

/*
 * Whether admin sign-in asks for an authenticator code (ADMIN_REQUIRE_2FA on the admin API).
 * When it is off, sign-in is email and password only and sensitive actions ask for the
 * password again. Fetched once per page load.
 */
let cached: Promise<boolean> | null = null;

export function loadRequire2fa(): Promise<boolean> {
  cached ??= request<{ require_2fa: boolean }>("/auth/config")
    .then((r) => r.require_2fa)
    .catch(() => {
      cached = null;
      return true; // unknown: assume the stricter flow
    });
  return cached;
}

/** null while loading. */
export function useRequire2fa(): boolean | null {
  const [value, setValue] = useState<boolean | null>(null);
  useEffect(() => {
    let live = true;
    loadRequire2fa().then((v) => live && setValue(v));
    return () => {
      live = false;
    };
  }, []);
  return value;
}
