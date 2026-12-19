"use client";

import { useState, type ReactNode } from "react";

import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { Field, Textarea } from "@/components/ui/field";
import { InlineError } from "@/components/ui/states";

/** Confirm an action, optionally with a reason that goes into the audit log. */
export function ActionDialog({
  open,
  onClose,
  title,
  description,
  confirmLabel,
  danger,
  reasonLabel,
  children,
  onConfirm,
}: {
  open: boolean;
  onClose: () => void;
  title: string;
  description?: ReactNode;
  confirmLabel: string;
  danger?: boolean;
  /** when set, a reason (3+ characters) is required */
  reasonLabel?: string;
  children?: ReactNode;
  onConfirm: (reason: string) => Promise<void>;
}) {
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await onConfirm(reason.trim());
      setReason("");
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : "That did not work.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Dialog open={open} onClose={onClose} title={title} description={description}>
      <form onSubmit={submit} className="flex flex-col gap-3">
        {children}
        {reasonLabel && (
          <Field label={reasonLabel} htmlFor="action-reason" hint="Recorded in the audit log">
            <Textarea id="action-reason" rows={3} required minLength={3} value={reason} onChange={(e) => setReason(e.target.value)} />
          </Field>
        )}
        <InlineError message={error} />
        <div className="flex justify-end gap-2">
          <Button type="button" variant="ghost" onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" variant={danger ? "danger" : "primary"} disabled={busy || (Boolean(reasonLabel) && reason.trim().length < 3)}>
            {busy ? "Working…" : confirmLabel}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}
