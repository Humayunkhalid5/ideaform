"use client";

import { useEffect, useRef, type ReactNode } from "react";

import { cn } from "@/lib/utils";

import { prefersReducedMotion, usePointerTilt } from "./useScrollScene";

/** Shows a whole section once, the first time it enters the viewport. */
export function Reveal({
  children,
  className,
  as: Tag = "div",
  delay = 0,
}: {
  children: ReactNode;
  className?: string;
  as?: "div" | "section" | "li";
  delay?: number;
}) {
  const ref = useRef<HTMLElement>(null);

  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    if (prefersReducedMotion() || typeof IntersectionObserver === "undefined") {
      el.dataset.shown = "";
      return;
    }
    // watch the whole section, so its columns appear together (delays keep the stagger) and a
    // short text column never stays empty beside a taller card that already showed
    const target = el.closest("section") ?? el;
    const io = new IntersectionObserver(
      ([entry]) => {
        // also when a jump (nav link, anchor) has already passed the section
        if (entry.isIntersecting || entry.boundingClientRect.top < 0) {
          el.dataset.shown = "";
          io.disconnect();
        }
      },
      { threshold: 0, rootMargin: "0px 0px -15% 0px" },
    );
    io.observe(target);
    // a jump from below the section to past it never crosses the viewport, so the observer
    // stays silent: a passive scroll check shows anything the reader has already passed
    const passed = () => {
      if (target.getBoundingClientRect().top < 0) {
        el.dataset.shown = "";
        window.removeEventListener("scroll", passed);
        io.disconnect();
      }
    };
    window.addEventListener("scroll", passed, { passive: true });
    return () => {
      io.disconnect();
      window.removeEventListener("scroll", passed);
    };
  }, []);

  return (
    <Tag
      ref={ref as never}
      className={cn("reveal", className)}
      style={delay ? ({ "--reveal-delay": `${delay}ms` } as React.CSSProperties) : undefined}
    >
      {children}
    </Tag>
  );
}

/** A surface that leans toward the pointer in 3D (fine pointers only). */
export function TiltSurface({ children, className }: { children: ReactNode; className?: string }) {
  const ref = useRef<HTMLDivElement>(null);
  usePointerTilt(ref);
  return (
    <div ref={ref} className={cn("tilt-zone", className)}>
      <div className="tilt-surface">{children}</div>
    </div>
  );
}
