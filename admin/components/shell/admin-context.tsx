"use client";

import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from "react";

import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { Input } from "@/components/ui/field";
import { InlineError } from "@/components/ui/states";
import { ApiError, onReauthRequired, request, setCsrf } from "@/lib/api";
import { useRequire2fa } from "@/lib/auth-config";
import type { Admin } from "@/lib/types";

type Ctx = {
  admin: Admin;
  can: (perm: string) => boolean;
  reload: () => Promise<void>;
};

const AdminContext = createContext<Ctx | null>(null);

export function useAdmin(): Ctx {
  const ctx = useContext(AdminContext);
  if (!ctx) throw new Error("useAdmin outside AdminProvider");
  return ctx;
}

export function AdminProvider({ children, fallback }: { children: ReactNode; fallback: (error: string | null, retry: () => void) => ReactNode }) {
  const [admin, setAdmin] = useState<Admin | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);

  const load = useCallback(async () => {
    const me = await request<{ admin: Admin; csrf_token: string | null }>("/auth/me");
    setCsrf(me.csrf_token);
    setAdmin(me.admin);
  }, []);

  useEffect(() => {
    setError(null);
    load().catch((err) => {
      if (err instanceof ApiError && err.status === 401) {
        window.location.href = `/login?next=${encodeURIComponent(window.location.pathname)}`;
      } else {
        setError(err instanceof Error ? err.message : "The admin API did not answer.");
      }
    });
  }, [load, attempt]);

  if (!admin) return <>{fallback(error, () => setAttempt((n) => n + 1))}</>;
  const perms = new Set(admin.permissions ?? []);
  return (
    <AdminContext.Provider value={{ admin, can: (p) => perms.has(p), reload: load }}>
      <ReauthGate />
      {children}
    </AdminContext.Provider>
  );
}

/** Opens when the API answers "confirm it is you" and retries the action after a fresh code. */
function ReauthGate() {
  const [open, setOpen] = useState(false);
  const [code, setCode] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const resolver = useRef<((ok: boolean) => void) | null>(null);
  const require2fa = useRequire2fa();
  const withPassword = require2fa === false;

  useEffect(() => {
    onReauthRequired(
      () =>
        new Promise<boolean>((resolve) => {
          resolver.current = resolve;
          setCode("");
          setError(null);
          setOpen(true);
        }),
    );
    return () => onReauthRequired(null);
  }, []);

  function finish(ok: boolean) {
    setOpen(false);
    resolver.current?.(ok);
    resolver.current = null;
  }

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const body = withPassword ? { password: code } : { code: code.replace(/\s/g, "") };
      await request("/auth/reauth", { method: "POST", body });
      finish(true);
    } catch (err) {
      setError(err instanceof Error ? err.message : withPassword ? "That password did not work." : "That code did not work.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Dialog
      open={open}
      onClose={() => finish(false)}
      title="Confirm it is you"
      description={
        withPassword
          ? "This action needs your password again."
          : "This action needs a fresh code from your authenticator app."
      }
    >
      <form onSubmit={submit} className="flex flex-col gap-3">
        {withPassword ? (
          <Input
            autoFocus
            type="password"
            autoComplete="current-password"
            placeholder="Your password"
            value={code}
            onChange={(e) => setCode(e.target.value)}
            aria-label="Password"
          />
        ) : (
          <Input
            autoFocus
            inputMode="numeric"
            autoComplete="one-time-code"
            placeholder="6-digit code"
            value={code}
            onChange={(e) => setCode(e.target.value)}
            aria-label="Authenticator code"
          />
        )}
        <InlineError message={error} />
        <div className="flex justify-end gap-2">
          <Button type="button" variant="ghost" onClick={() => finish(false)}>
            Cancel
          </Button>
          <Button type="submit" disabled={busy || (withPassword ? code.length === 0 : code.replace(/\s/g, "").length < 6)}>
            Confirm
          </Button>
        </div>
      </form>
    </Dialog>
  );
}
