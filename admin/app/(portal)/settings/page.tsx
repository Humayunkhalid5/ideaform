"use client";

import { useEffect, useState } from "react";

import { RequirePermission } from "@/components/shell/guards";
import { Button } from "@/components/ui/button";
import { Field, Input, Select, Textarea } from "@/components/ui/field";
import { PageHeader } from "@/components/ui/page-header";
import { ErrorState, InlineError, TableSkeleton } from "@/components/ui/states";
import { request } from "@/lib/api";
import { useApi } from "@/lib/use-api";

type Values = {
  signup_mode: "open" | "invite_only" | "closed";
  maintenance_mode: boolean;
  maintenance_message: string;
  default_limits: { daily_token_limit?: number; max_projects?: number; max_runs_per_month?: number };
  feature_flags: Record<string, boolean>;
};

const FLAG_LABELS: Record<string, string> = {
  support_center: "Help and support pages in the product",
  data_export: "Users can download their own data",
  self_service_delete: "Users can delete their own account",
};

export default function SettingsPage() {
  const settings = useApi<{ values: Values; editable: boolean }>("/settings");
  const [values, setValues] = useState<Values | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (settings.data) setValues(settings.data.values);
  }, [settings.data]);

  async function save(e: React.FormEvent) {
    e.preventDefault();
    if (!values) return;
    setBusy(true);
    setError(null);
    setSaved(false);
    try {
      const result = await request<{ values: Values; editable: boolean }>("/settings", { method: "PUT", body: { values } });
      settings.setData(result);
      setSaved(true);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save.");
    } finally {
      setBusy(false);
    }
  }

  const editable = settings.data?.editable ?? false;
  const limit = (k: keyof Values["default_limits"]) => (e: React.ChangeEvent<HTMLInputElement>) =>
    values && setValues({ ...values, default_limits: { ...values.default_limits, [k]: Number(e.target.value.replace(/\D/g, "") || 0) } });

  return (
    <RequirePermission perm="dashboard.read">
      <div className="flex flex-col gap-5">
        <PageHeader eyebrow="Platform" title="Settings" description="Applies to the whole product at once. Every change is recorded." />
        {settings.error ? <div className="if-card"><ErrorState message={settings.error} onRetry={settings.reload} /></div> : !values ? (
          <div className="if-card"><TableSkeleton rows={4} cols={2} /></div>
        ) : (
          <form onSubmit={save} className="flex flex-col gap-4">
            <fieldset disabled={!editable} className="contents">
              <section className="if-card flex flex-col gap-3 p-5">
                <h2 className="t-title text-ink">Sign-ups</h2>
                <Field label="Who can create an account" htmlFor="s-signup">
                  <Select id="s-signup" value={values.signup_mode} onChange={(e) => setValues({ ...values, signup_mode: e.target.value as Values["signup_mode"] })}>
                    <option value="open">Anyone</option>
                    <option value="invite_only">Only people with an invitation</option>
                    <option value="closed">Nobody (sign-up closed)</option>
                  </Select>
                </Field>
              </section>

              <section className="if-card flex flex-col gap-3 p-5">
                <h2 className="t-title text-ink">Maintenance</h2>
                <label className="flex items-center gap-2 text-[13px] text-ink">
                  <input type="checkbox" checked={values.maintenance_mode} onChange={(e) => setValues({ ...values, maintenance_mode: e.target.checked })} />
                  Maintenance mode: signed-in users see the message below instead of the product
                </label>
                <Field label="Message" htmlFor="s-msg">
                  <Textarea id="s-msg" rows={2} maxLength={500} value={values.maintenance_message} onChange={(e) => setValues({ ...values, maintenance_message: e.target.value })} />
                </Field>
              </section>

              <section className="if-card flex flex-col gap-3 p-5">
                <h2 className="t-title text-ink">Default limits</h2>
                <p className="-mt-2 text-[12.5px] text-muted">Used when a plan leaves a limit empty.</p>
                <div className="grid gap-3 sm:grid-cols-3">
                  <Field label="Tokens a day" htmlFor="s-tok"><Input id="s-tok" inputMode="numeric" value={values.default_limits.daily_token_limit ?? ""} onChange={limit("daily_token_limit")} /></Field>
                  <Field label="Projects" htmlFor="s-proj"><Input id="s-proj" inputMode="numeric" value={values.default_limits.max_projects ?? ""} onChange={limit("max_projects")} /></Field>
                  <Field label="Runs a month" htmlFor="s-runs"><Input id="s-runs" inputMode="numeric" value={values.default_limits.max_runs_per_month ?? ""} onChange={limit("max_runs_per_month")} /></Field>
                </div>
              </section>

              <section className="if-card flex flex-col gap-2 p-5">
                <h2 className="t-title text-ink">Features</h2>
                {Object.entries(values.feature_flags).map(([key, on]) => (
                  <label key={key} className="flex items-center gap-2 text-[13px] text-ink">
                    <input type="checkbox" checked={on} onChange={(e) => setValues({ ...values, feature_flags: { ...values.feature_flags, [key]: e.target.checked } })} />
                    {FLAG_LABELS[key] ?? key}
                  </label>
                ))}
              </section>
            </fieldset>
            <InlineError message={error} />
            {saved && <p role="status" className="text-[13px] font-medium text-success">Settings saved.</p>}
            {editable ? (
              <Button type="submit" disabled={busy} className="self-start">{busy ? "Saving…" : "Save settings"}</Button>
            ) : (
              <p className="text-[12.5px] text-muted">You can view these settings; changing them needs the settings.write permission.</p>
            )}
          </form>
        )}
      </div>
    </RequirePermission>
  );
}
