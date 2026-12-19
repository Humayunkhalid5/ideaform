"use client";

import { Loader2 } from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";

import { PasswordStrength } from "@/components/auth/PasswordStrength";
import { Logo } from "@/components/brand/Logo";
import { Button } from "@/components/ui/button";
import { Field, Input } from "@/components/ui/field";
import { saas } from "@/lib/saas";

export default function ResetPasswordPage() {
  return (
    <main className="grid min-h-screen place-items-center bg-canvas px-5 py-10">
      <div className="flex w-full max-w-[400px] flex-col gap-6">
        <Logo href="/" />
        <Suspense fallback={null}>
          <ResetFlow />
        </Suspense>
      </div>
    </main>
  );
}

function ResetFlow() {
  const token = useSearchParams().get("token");
  return token ? <ChooseNew token={token} /> : <AskForLink />;
}

function AskForLink() {
  const [email, setEmail] = useState("");
  const [sent, setSent] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await saas.requestPasswordReset(email.trim());
      setSent(true);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Something went wrong. Try again.");
    } finally {
      setBusy(false);
    }
  }

  if (sent) {
    return (
      <div className="flex flex-col gap-2">
        <h1 className="t-section text-ink">Check your email</h1>
        <p className="t-body text-muted">If an account uses {email}, a link to choose a new password is on its way. It works for one hour.</p>
        <Link href="/login" className="mt-2 text-[13px] font-medium text-primary underline-offset-4 hover:underline">Back to sign in</Link>
      </div>
    );
  }
  return (
    <form onSubmit={submit} className="flex flex-col gap-4">
      <div className="flex flex-col gap-1.5">
        <h1 className="t-section text-ink">Reset your password</h1>
        <p className="t-body text-muted">Enter the email of your account and we send you a link.</p>
      </div>
      <Field label="Email" htmlFor="email">
        <Input id="email" type="email" autoComplete="email" required value={email} onChange={(e) => setEmail(e.target.value)} />
      </Field>
      {error && <p role="alert" className="rounded-lg border border-danger/25 bg-danger-soft px-3 py-2 text-[12.5px] text-danger">{error}</p>}
      <Button type="submit" size="lg" disabled={busy}>{busy ? <Loader2 className="size-4 animate-spin" /> : "Send reset link"}</Button>
      <Link href="/login" className="text-center text-[13px] text-muted hover:text-ink">Back to sign in</Link>
    </form>
  );
}

function ChooseNew({ token }: { token: string }) {
  const router = useRouter();
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(false);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (password.length < 8) {
      setError("Password must be at least 8 characters.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await saas.confirmPasswordReset(token, password);
      setDone(true);
      setTimeout(() => router.push("/login"), 1500);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Something went wrong. Try again.");
      setBusy(false);
    }
  }

  if (done) {
    return (
      <div className="flex flex-col gap-2">
        <h1 className="t-section text-ink">Password changed</h1>
        <p className="t-body text-muted">You were signed out everywhere. Sign in with your new password.</p>
      </div>
    );
  }
  return (
    <form onSubmit={submit} className="flex flex-col gap-4">
      <h1 className="t-section text-ink">Choose a new password</h1>
      <Field label="New password" htmlFor="password" hint="At least 8 characters">
        <Input id="password" type="password" autoComplete="new-password" required value={password} onChange={(e) => setPassword(e.target.value)} />
        <PasswordStrength password={password} />
      </Field>
      {error && <p role="alert" className="rounded-lg border border-danger/25 bg-danger-soft px-3 py-2 text-[12.5px] text-danger">{error}</p>}
      <Button type="submit" size="lg" disabled={busy}>{busy ? <Loader2 className="size-4 animate-spin" /> : "Save new password"}</Button>
    </form>
  );
}
