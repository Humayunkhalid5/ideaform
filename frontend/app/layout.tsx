import type { Metadata } from "next";

import { MotionFX } from "@/components/motion/MotionFX";
import { QAAgentMount } from "@/components/qa/QAAgentMount";
import { themeScript } from "@/components/ui/theme-toggle";
import { APP_NAME, TAGLINE } from "@/lib/constants";

import "./globals.css";
import "./motion.css";

// admin-only QA & Status panel; inlined at build time, so with the flag off nothing ships
const QA_AGENT_ENABLED = process.env.NEXT_PUBLIC_ENABLE_QA_AGENT === "true";

export const metadata: Metadata = {
  title: {
    default: `${APP_NAME} — ${TAGLINE}`,
    template: `%s · ${APP_NAME}`,
  },
  description:
    "IdeaForm researches, evaluates and designs your business, software or technology idea, with evidence you can check.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" suppressHydrationWarning>
      <head>
        <link rel="preconnect" href="https://fonts.googleapis.com" />
        <link rel="preconnect" href="https://fonts.gstatic.com" crossOrigin="anonymous" />
        <link
          rel="stylesheet"
          href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&family=JetBrains+Mono:wght@400;500&display=swap"
        />
        <script dangerouslySetInnerHTML={{ __html: themeScript }} />
      </head>
      <body>
        <MotionFX />
        {children}
        {QA_AGENT_ENABLED && <QAAgentMount />}
      </body>
    </html>
  );
}
