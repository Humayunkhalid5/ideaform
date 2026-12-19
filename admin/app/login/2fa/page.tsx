"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";

import { AuthFrame } from "@/components/shell/AuthFrame";
import { Button } from "@/components/ui/button";
import { Field, Input } from "@/components/ui/field";
import { InlineError } from "@/components/ui/states";
import { request, setCsrf } from "@/lib/api";

function SecondFactor() {
  const params = useSearchParams();
  const [useRecovery, setUseRecovery] = useState(false);
  const [code, setCode] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const body = useRecovery ? { recovery_code: code } : { code: code.replace(/\s/g, "") };
      const result = await request<{ csrf_token: string }>("/auth/2fa", { method: "POST", body });
      setCsrf(result.csrf_token);
      const next = params.get("next");
      window.location.href = next && next.startsWith("/") && !next.startsWith("//") ? next : "/";
    } catch (err) {
      setError(err instanceof Error ? err.message : "That code did not work.");
      setBusy(false);
    }
  }

  return (
    <AuthFrame
      title="Two-step verification"
      subtitle={useRecovery ? "Enter one of your recovery codes. Each code works once." : "Enter the 6-digit code from your authenticator app."}
    >
      <form onSubmit={submit} className="flex flex-col gap-4">
        <Field label={useRecovery ? "Recovery code" : "Authenticator code"} htmlFor="code">
          <Input
            id="code"
            autoFocus
            required
            inputMode={useRecovery ? "text" : "numeric"}
            autoComplete="one-time-code"
            placeholder={useRecovery ? "abcde-fghjk" : "123456"}
            value={code}
            onChange={(e) => setCode(e.target.value)}
            className="font-mono tracking-widest"
          />
        </Field>
        <InlineError message={error} />
        <Button type="submit" disabled={busy}>
          {busy ? "Verifying…" : "Sign in"}
        </Button>
        <div className="flex items-center justify-between text-[12.5px]">
          <button type="button" className="text-primary hover:underline" onClick={() => { setUseRecovery((v) => !v); setCode(""); setError(null); }}>
            {useRecovery ? "Use the authenticator app" : "Use a recovery code"}
          </button>
          <Link href="/login" className="text-muted hover:text-ink">
            Start again
          </Link>
        </div>
      </form>
    </AuthFrame>
  );
}

export default function SecondFactorPage() {
  return (
    <Suspense>
      <SecondFactor />
    </Suspense>
  );
}
