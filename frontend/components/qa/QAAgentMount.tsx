"use client";

import dynamic from "next/dynamic";

// The QA & Status panel's code is only fetched when NEXT_PUBLIC_ENABLE_QA_AGENT=true:
// with the flag off, the root layout does not render this component at all.
const FloatingQAAgent = dynamic(
  () => import("./FloatingQAAgent").then((m) => m.FloatingQAAgent),
  { ssr: false },
);

export function QAAgentMount() {
  return <FloatingQAAgent />;
}
