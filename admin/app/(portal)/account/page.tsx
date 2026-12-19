"use client";

import { Copy } from "lucide-react";
import { useState } from "react";

import { useAdminSafe } from "@/components/shell/guards";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Field, Input } from "@/components/ui/field";
import { PageHeader } from "@/components/ui/page-header";
import { InlineError, TableSkeleton } from "@/components/ui/states";
import { Table, Td, Th, Tr } from "@/components/ui/table";
import { request } from "@/lib/api";
import { useRequire2fa } from "@/lib/auth-config";
import { fmtDateTime, fmtRelative } from "@/lib/format";
import { useApi } from "@/lib/use-api";

type SessionRow = { id: string; ip: string | null; user_agent: string | null; created_at: string; last_used_at: string | null; expires_at: string; current: boolean };

export default function AccountPage() {
  const { admin } = useAdminSafe();
  const require2fa = useRequire2fa();
  return (
    <div className="flex flex-col gap-5">
      <PageHeader eyebrow="Your account" title={admin.full_name || admin.email} description={`${admin.email} · ${admin.roles.map((r) => r.name).join(", ")}`} />
      <div className="grid gap-4 lg:grid-cols-2">
        <PasswordCard />
        {/* recovery codes stand in for the authenticator, so they only matter while it is required */}
        {require2fa && admin.totp_enabled && <RecoveryCard />}
      </div>
      <SessionsCard />
    </div>
  );
}

function PasswordCard() {
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    setDone(null);
    try {
      const r = await request<{ other_sessions_revoked: number }>("/account/password", { method: "POST", body: { current_password: current, new_password: next } });
      setDone(`Password changed. ${r.other_sessions_revoked} other session(s) were signed out.`);
      setCurrent("");
      setNext("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not change the password.");
    } finally {
      setBusy(false);
    }
  }
  return (
    <form onSubmit={submit} className="if-card flex flex-col gap-3 p-5">
      <h2 className="t-title text-ink">Change password</h2>
      <Field label="Current password" htmlFor="pw-cur"><Input id="pw-cur" type="password" autoComplete="current-password" required value={current} onChange={(e) => setCurrent(e.target.value)} /></Field>
      <Field label="New password" htmlFor="pw-new" hint="At least 12 characters, not a common password"><Input id="pw-new" type="password" autoComplete="new-password" required minLength={12} value={next} onChange={(e) => setNext(e.target.value)} /></Field>
      <InlineError message={error} />
      {done && <p role="status" className="text-[13px] font-medium text-success">{done}</p>}
      <Button type="submit" disabled={busy} className="self-start">{busy ? "Saving…" : "Change password"}</Button>
    </form>
  );
}

function RecoveryCard() {
  const [codes, setCodes] = useState<string[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  async function regenerate() {
    setError(null);
    try {
      const r = await request<{ recovery_codes: string[] }>("/account/recovery-codes", { method: "POST" });
      setCodes(r.recovery_codes);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not create codes.");
    }
  }
  return (
    <section className="if-card flex flex-col gap-3 p-5">
      <h2 className="t-title text-ink">Recovery codes</h2>
      <p className="text-[13px] text-muted">Each code signs you in once if you lose your authenticator. Creating new codes cancels the old ones; you confirm with your authenticator first.</p>
      {codes && (
        <>
          <ul className="grid grid-cols-2 gap-1.5 rounded-lg bg-surface-soft p-3 font-mono text-[13px] text-ink">
            {codes.map((c) => <li key={c}>{c}</li>)}
          </ul>
          <Button size="sm" variant="ghost" className="self-start" onClick={() => navigator.clipboard.writeText(codes.join("\n"))}><Copy className="size-4" /> Copy codes</Button>
          <p className="text-[12.5px] font-medium text-warning">Store them now; they are not shown again.</p>
        </>
      )}
      <InlineError message={error} />
      <Button size="sm" variant="secondary" className="self-start" onClick={regenerate}>Create new codes</Button>
    </section>
  );
}

function SessionsCard() {
  const sessions = useApi<SessionRow[]>("/account/sessions");
  const [error, setError] = useState<string | null>(null);
  async function revoke(id: string) {
    setError(null);
    try {
      await request(`/account/sessions/${id}`, { method: "DELETE" });
      await sessions.reload();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not sign out that session.");
    }
  }
  return (
    <section className="if-card flex flex-col">
      <h2 className="t-title border-b border-line p-4 text-ink">Signed-in sessions</h2>
      {error && <div className="p-4"><InlineError message={error} /></div>}
      {!sessions.data ? <TableSkeleton rows={2} /> : (
        <Table>
          <thead><tr><Th>Device</Th><Th>IP</Th><Th>Signed in</Th><Th>Last used</Th><Th /></tr></thead>
          <tbody>
            {sessions.data.map((s) => (
              <Tr key={s.id}>
                <Td className="max-w-[340px] truncate" title={s.user_agent ?? undefined}>{s.user_agent ?? "Unknown"} {s.current && <Badge tone="success">this one</Badge>}</Td>
                <Td className="font-mono text-[12px] text-muted">{s.ip ?? "—"}</Td>
                <Td className="text-muted">{fmtDateTime(s.created_at)}</Td>
                <Td className="text-muted">{fmtRelative(s.last_used_at)}</Td>
                <Td className="text-right">{!s.current && <Button size="sm" variant="ghost" onClick={() => revoke(s.id)}>Sign out</Button>}</Td>
              </Tr>
            ))}
          </tbody>
        </Table>
      )}
    </section>
  );
}
