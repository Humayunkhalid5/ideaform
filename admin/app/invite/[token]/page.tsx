"use client";

import { Check, Copy } from "lucide-react";
import Link from "next/link";
import { use, useEffect, useState } from "react";

import { AuthFrame } from "@/components/shell/AuthFrame";
import { Button } from "@/components/ui/button";
import { Field, Input } from "@/components/ui/field";
import { ErrorState, InlineError } from "@/components/ui/states";
import { request } from "@/lib/api";
import { useRequire2fa } from "@/lib/auth-config";

type Invite = { email: string; expires_at: string; roles: string[] };
type Enrolment = { otpauth_uri: string; secret: string; qr_svg: string };

export default function InvitePage({
  params,
}: {
  params: Promise<{ token: string }>;
}) {
  const { token } = use(params);
  const [invite, setInvite] = useState<Invite | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [enrolment, setEnrolment] = useState<Enrolment | null>(null);
  const [fullName, setFullName] = useState("");
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [code, setCode] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [codes, setCodes] = useState<string[] | null>(null);
  const [copied, setCopied] = useState(false);
  const require2fa = useRequire2fa();

  useEffect(() => {
    request<Invite>(`/auth/invite/${encodeURIComponent(token)}`)
      .then(setInvite)
      .catch((err) =>
        setLoadError(
          err instanceof Error ? err.message : "This invitation is not valid.",
        ),
      );
  }, [token]);

  async function enrol() {
    setBusy(true);
    setError(null);
    try {
      setEnrolment(
        await request<Enrolment>("/auth/totp/enroll", {
          method: "POST",
          body: { token },
        }),
      );
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Could not start the set-up.",
      );
    } finally {
      setBusy(false);
    }
  }

  async function accept(e: React.FormEvent) {
    e.preventDefault();
    if (password !== confirm) {
      setError("The two passwords are not the same.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const result = await request<{ recovery_codes: string[] }>(
        "/auth/invite/accept",
        {
          method: "POST",
          body: {
            token,
            full_name: fullName,
            password,
            code: code.replace(/\s/g, "") || undefined,
          },
        },
      );
      setCodes(result.recovery_codes);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Could not finish the set-up.",
      );
    } finally {
      setBusy(false);
    }
  }

  if (loadError) {
    return (
      <AuthFrame title="Invitation">
        <ErrorState message={loadError} />
      </AuthFrame>
    );
  }
  if (!invite || require2fa === null) {
    return (
      <AuthFrame title="Invitation">
        <p className="text-[13px] text-muted">Checking your invitation…</p>
      </AuthFrame>
    );
  }

  if (codes && codes.length === 0) {
    return (
      <AuthFrame
        title="Your admin account is ready"
        subtitle={`Sign in with ${invite.email} and the password you chose.`}
      >
        <Link
          href="/login"
          className="text-center text-[13.5px] font-medium text-primary hover:underline"
        >
          Continue to sign in
        </Link>
      </AuthFrame>
    );
  }

  if (codes) {
    return (
      <AuthFrame
        title="Save your recovery codes"
        subtitle="If you lose your phone, each of these codes signs you in once. They are shown only now. Store them in a password manager."
      >
        <ol className="grid grid-cols-2 gap-2 rounded-lg bg-surface-soft p-3 font-mono text-[13px] text-ink">
          {codes.map((c) => (
            <li key={c}>{c}</li>
          ))}
        </ol>
        <Button
          variant="secondary"
          onClick={() => {
            navigator.clipboard
              .writeText(codes.join("\n"))
              .then(() => setCopied(true))
              .catch(() => null);
          }}
        >
          {copied ? <Check className="size-4" /> : <Copy className="size-4" />}
          {copied ? "Copied" : "Copy codes"}
        </Button>
        <Link
          href="/login"
          className="text-center text-[13.5px] font-medium text-primary hover:underline"
        >
          Continue to sign in
        </Link>
      </AuthFrame>
    );
  }

  return (
    <AuthFrame
      title="Set up your admin account"
      subtitle={
        <>
          {invite.email} · {invite.roles.join(", ")}. The link expires{" "}
          {new Date(invite.expires_at).toLocaleString()}.
        </>
      }
    >
      {require2fa && !enrolment ? (
        <div className="flex flex-col gap-3">
          <p className="text-[13.5px] text-ink">
            Admin accounts always use two-step sign-in. First, add IdeaForm
            Admin to an authenticator app (Google Authenticator, 1Password,
            Authy…).
          </p>
          <InlineError message={error} />
          <Button onClick={enrol} disabled={busy}>
            Show the QR code
          </Button>
        </div>
      ) : (
        <form onSubmit={accept} className="flex flex-col gap-4">
          {enrolment && (
            <>
              <div className="flex flex-col items-center gap-2 rounded-lg border border-line bg-surface p-3">
                {/* the SVG comes from our own API (qrcode library output), not from user input */}
                <div
                  className="size-44 [&_svg]:size-full"
                  dangerouslySetInnerHTML={{ __html: enrolment.qr_svg }}
                />
                <p className="text-center text-[12px] text-muted">
                  Cannot scan? Enter this key:{" "}
                  <span className="font-mono text-ink">{enrolment.secret}</span>
                </p>
              </div>
              <Field label="Code from the app" htmlFor="code">
                <Input
                  id="code"
                  inputMode="numeric"
                  autoComplete="one-time-code"
                  required
                  value={code}
                  onChange={(e) => setCode(e.target.value)}
                />
              </Field>
            </>
          )}
          <Field label="Your name" htmlFor="name">
            <Input
              id="name"
              required
              autoComplete="name"
              value={fullName}
              onChange={(e) => setFullName(e.target.value)}
            />
          </Field>
          <Field
            label="Password"
            htmlFor="password"
            hint="At least 12 characters, not a common one"
          >
            <Input
              id="password"
              type="password"
              autoComplete="new-password"
              required
              minLength={12}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
          </Field>
          <Field label="Repeat password" htmlFor="confirm">
            <Input
              id="confirm"
              type="password"
              autoComplete="new-password"
              required
              value={confirm}
              onChange={(e) => setConfirm(e.target.value)}
            />
          </Field>
          <InlineError message={error} />
          <Button type="submit" disabled={busy}>
            {busy ? "Saving…" : "Finish set-up"}
          </Button>
        </form>
      )}
    </AuthFrame>
  );
}
