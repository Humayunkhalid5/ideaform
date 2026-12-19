"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";

import { AuthFrame } from "@/components/shell/AuthFrame";
import { Button } from "@/components/ui/button";
import { Field, Input } from "@/components/ui/field";
import { InlineError } from "@/components/ui/states";
import { request, setCsrf } from "@/lib/api";
import { useRequire2fa } from "@/lib/auth-config";

function LoginForm() {
  const router = useRouter();
  const params = useSearchParams();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const require2fa = useRequire2fa();

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const result = await request<{ step: "2fa" | "done"; csrf_token?: string }>("/auth/login", {
        method: "POST",
        body: { email, password },
      });
      const next = params.get("next");
      if (result.step === "done") {
        // ADMIN_REQUIRE_2FA is off: the password alone opened the session
        setCsrf(result.csrf_token);
        window.location.href = next && next.startsWith("/") && !next.startsWith("//") ? next : "/";
        return;
      }
      router.push(`/login/2fa${next ? `?next=${encodeURIComponent(next)}` : ""}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Sign-in failed.");
      setBusy(false);
    }
  }

  return (
    <AuthFrame title="Sign in to the admin portal" subtitle={
        require2fa === false
          ? "Use your admin account email and password."
          : "Use your admin account. You will confirm with your authenticator app next."
      }>
      <form onSubmit={submit} className="flex flex-col gap-4">
        <Field label="Email" htmlFor="email">
          <Input id="email" type="email" autoComplete="username" required value={email} onChange={(e) => setEmail(e.target.value)} />
        </Field>
        <Field label="Password" htmlFor="password">
          <Input
            id="password"
            type="password"
            autoComplete="current-password"
            required
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
        </Field>
        <InlineError message={error} />
        <Button type="submit" disabled={busy}>
          {busy ? "Checking…" : require2fa === false ? "Sign in" : "Continue"}
        </Button>
      </form>
    </AuthFrame>
  );
}

export default function LoginPage() {
  return (
    <Suspense>
      <LoginForm />
    </Suspense>
  );
}
