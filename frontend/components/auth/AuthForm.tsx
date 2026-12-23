"use client";

import { ArrowRight, Eye, EyeOff, Loader2, Lock } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { PasswordStrength } from "@/components/auth/PasswordStrength";
import { AuthArt } from "@/components/auth/AuthArt";
import { AuthCards } from "@/components/auth/AuthCards";
import { Logo } from "@/components/brand/Logo";
import { Button } from "@/components/ui/button";
import { Field, Input } from "@/components/ui/field";
import { api, setToken } from "@/lib/api";

type Mode = "login" | "register";

// Same promise as the landing hero, split into its two beats.
const PUNCH_LINE = ["Describe it once.", "Leave with evidence, scores and a plan."] as const;

export function AuthForm({ mode }: { mode: Mode }) {
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [name, setName] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const isLogin = mode === "login";

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setError(null);

    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) {
      setError("Enter a valid email address.");
      return;
    }
    if (password.length < 8) {
      setError("Password must be at least 8 characters.");
      return;
    }

    setBusy(true);
    try {
      if (!isLogin) {
        await api.register(email, password, name.trim() || undefined);
      }
      const { access_token } = await api.login(email, password);
      setToken(access_token);
      router.push("/dashboard");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Something went wrong. Try again.");
      setBusy(false);
    }
  }

  return (
    <main className="grid min-h-screen bg-canvas lg:grid-cols-[1.05fr_1fr]">
      {/* ---------------- Brand panel: the whole left half, edge to edge ---------------- */}
      <div className="hidden lg:block">
      <section className="if-dark-scope sticky top-0 flex h-screen flex-col overflow-hidden bg-brand-navy p-8 text-white">
        <AuthArt />

        <div className="relative z-10 flex items-center justify-between">
          <Logo href="/" className="text-white" size="size-10" />
          <Link
            href="/"
            className="inline-flex items-center gap-1.5 rounded-full border border-white/20 bg-white/10 px-3 py-1.5 text-[12px] font-medium text-white/90 backdrop-blur-sm transition-colors hover:bg-white/20 hover:text-white"
          >
            Back to website <ArrowRight className="size-3.5" />
          </Link>
        </div>

        <div className="flex flex-1 items-center py-6">
          <AuthCards />
        </div>

        {/* the punch line, and nothing else: each word rises in */}
        <h2 className="if-word-rise relative z-10 mx-auto mb-2 max-w-md text-balance text-center text-[clamp(1.4rem,2vw,1.9rem)] font-bold leading-[1.15] tracking-[-0.03em]">
          <span className="block">
            {PUNCH_LINE[0].split(" ").map((word, i) => (
              <span key={i} style={{ "--i": i } as React.CSSProperties}>
                {word}&nbsp;
              </span>
            ))}
          </span>
          {/* terracotta to cyan, word by word (a clipped gradient breaks once the words animate) */}
          <span className="block">
            {PUNCH_LINE[1].split(" ").map((word, i, words) => (
              <span
                key={i}
                style={
                  {
                    "--i": i + 3,
                    color: `color-mix(in oklab, var(--if-brand-copper), var(--if-brand-teal) ${Math.round(
                      (i / (words.length - 1)) * 100,
                    )}%)`,
                  } as React.CSSProperties
                }
              >
                {word}&nbsp;
              </span>
            ))}
          </span>
        </h2>
      </section>
      </div>

      {/* ---------------- Form panel ---------------- */}
      <section className="flex flex-col justify-center px-5 py-10 sm:px-12">
        <div data-reveal className="mx-auto w-full max-w-[400px]">
          <div className="mb-8 lg:hidden">
            <Logo href="/" />
          </div>

          <div className="mb-7 flex flex-col gap-2">
            <h1 className="text-[clamp(1.9rem,3vw,2.5rem)] font-semibold leading-[1.08] tracking-[-0.035em]">
              <span className="if-heading">{isLogin ? "Welcome back" : "Create an account"}</span>
            </h1>
            <p className="t-body text-muted">
              {isLogin ? "New here? " : "Already have an account? "}
              <Link
                href={isLogin ? "/register" : "/login"}
                className="font-medium text-primary underline-offset-4 hover:underline"
              >
                {isLogin ? "Create an account" : "Sign in"}
              </Link>
            </p>
          </div>

          <form onSubmit={submit} className="flex flex-col gap-4" noValidate>
            {!isLogin && (
              <Field label="Full name" htmlFor="name" hint="Optional">
                <Input
                  id="name"
                  autoComplete="name"
                  placeholder="Ayesha Khan"
                  value={name}
                  onChange={(event) => setName(event.target.value)}
                />
              </Field>
            )}

            <Field label="Email" htmlFor="email">
              <Input
                id="email"
                type="email"
                autoComplete="email"
                placeholder="you@example.com"
                value={email}
                onChange={(event) => setEmail(event.target.value)}
              />
            </Field>

            <Field
              label="Password"
              htmlFor="password"
              hint={isLogin ? undefined : "At least 8 characters"}
            >
              <div className="relative">
                <Input
                  id="password"
                  type={showPassword ? "text" : "password"}
                  autoComplete={isLogin ? "current-password" : "new-password"}
                  placeholder="••••••••"
                  className="pr-11"
                  value={password}
                  onChange={(event) => setPassword(event.target.value)}
                />
                <button
                  type="button"
                  onClick={() => setShowPassword((value) => !value)}
                  aria-label={showPassword ? "Hide password" : "Show password"}
                  className="absolute right-1.5 top-1/2 grid size-8 -translate-y-1/2 place-items-center rounded-md text-muted transition-colors hover:bg-surface-soft hover:text-ink"
                >
                  {showPassword ? <EyeOff className="size-4" /> : <Eye className="size-4" />}
                </button>
              </div>
              {!isLogin && <PasswordStrength password={password} />}
            </Field>
            {isLogin && (
              <Link href="/reset-password" className="-mt-2 self-end text-[12.5px] font-medium text-primary underline-offset-4 hover:underline">
                Forgot your password?
              </Link>
            )}

            {error && (
              <p
                role="alert"
                className="rounded-lg border border-danger/25 bg-danger-soft px-3 py-2 text-[12.5px] text-danger"
              >
                {error}
              </p>
            )}

            <Button type="submit" size="lg" className="mt-1 w-full" disabled={busy}>
              {busy ? (
                <>
                  <Loader2 className="size-4 animate-spin" /> Working…
                </>
              ) : (
                <>
                  {isLogin ? "Sign in" : "Create account"}
                  <ArrowRight className="size-4" />
                </>
              )}
            </Button>
          </form>

          <p className="mt-6 flex items-center justify-center gap-1.5 text-[12px] text-muted">
            <Lock className="size-3.5" /> Your projects are private to your account.
          </p>
        </div>
      </section>
    </main>
  );
}
