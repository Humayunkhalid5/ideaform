"use client";

import dynamic from "next/dynamic";

// Loaded on the client only, after the page: the floating assistant never delays the first
// paint. It renders nothing until someone is signed in and on a project page (or is an admin
// with NEXT_PUBLIC_ENABLE_QA_AGENT=true).
const FloatingQAAgent = dynamic(
  () => import("./FloatingQAAgent").then((m) => m.FloatingQAAgent),
  { ssr: false },
);

export function QAAgentMount() {
  return <FloatingQAAgent />;
}
