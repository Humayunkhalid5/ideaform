"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { BrandMark } from "@/components/brand/Logo";
import { startImpersonation } from "@/lib/saas";

/**
 * Entry point of a support agent's read-only view. The admin portal opens
 * /impersonate#token=…; the token stays in the fragment (never sent to a server log),
 * replaces this tab's session, and the workspace then shows a read-only banner.
 */
export default function ImpersonatePage() {
  const router = useRouter();
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const token = new URLSearchParams(window.location.hash.slice(1)).get("token");
    window.history.replaceState(null, "", "/impersonate");
    if (!token) {
      setError("This link has no access token. Open it again from the admin portal.");
      return;
    }
    startImpersonation(token);
    router.replace("/dashboard");
  }, [router]);

  return (
    <main className="grid min-h-screen place-items-center bg-canvas px-5">
      <div className="flex max-w-sm flex-col items-center gap-3 text-center">
        <BrandMark className="size-10 text-ink" animated={false} />
        <p className="text-[13px] text-muted">{error ?? "Opening the read-only view…"}</p>
      </div>
    </main>
  );
}
