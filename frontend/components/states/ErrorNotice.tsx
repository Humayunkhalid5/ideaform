import { AlertTriangle, RotateCw } from "lucide-react";

import { Button } from "@/components/ui/button";
import { friendlyError } from "@/lib/utils";

export function ErrorNotice({
  message,
  onRetry,
}: {
  message: string;
  onRetry?: () => void;
}) {
  return (
    <div
      role="alert"
      className="flex flex-col gap-3 rounded-card border border-if-danger/25 bg-if-danger/[0.06] p-4 text-[13px] text-if-danger sm:flex-row sm:items-center"
    >
      <AlertTriangle className="size-4 shrink-0" />
      {/* server detail (SQL, driver errors) never reaches the page */}
      <p className="flex-1 leading-snug">{friendlyError(message)}</p>
      {onRetry && (
        <Button variant="ghost" size="sm" className="text-if-danger" onClick={onRetry}>
          <RotateCw className="size-3.5" /> Try again
        </Button>
      )}
    </div>
  );
}
