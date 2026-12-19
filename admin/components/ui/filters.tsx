"use client";

import { Search } from "lucide-react";
import { useEffect, useState } from "react";

import { inputClass } from "@/components/ui/field";
import { cn } from "@/lib/utils";

/** Search box that reports after the user pauses typing. */
export function SearchBox({ value, onChange, placeholder, className }: { value: string; onChange: (v: string) => void; placeholder: string; className?: string }) {
  const [text, setText] = useState(value);
  useEffect(() => setText(value), [value]);
  useEffect(() => {
    const id = setTimeout(() => {
      if (text !== value) onChange(text);
    }, 300);
    return () => clearTimeout(id);
  }, [text, value, onChange]);
  return (
    <label className={cn("relative block", className)}>
      <span className="sr-only">{placeholder}</span>
      <Search className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-muted" />
      <input className={cn(inputClass, "h-9 pl-9 text-[13px]")} placeholder={placeholder} value={text} onChange={(e) => setText(e.target.value)} />
    </label>
  );
}

export function FilterSelect({
  label,
  value,
  onChange,
  options,
}: {
  label: string;
  value: string;
  onChange: (v: string) => void;
  options: { value: string; label: string }[];
}) {
  return (
    <label className="flex items-center gap-2 text-[12.5px] text-muted">
      <span>{label}</span>
      <select
        className={cn(inputClass, "h-9 w-auto cursor-pointer py-0 text-[13px]")}
        value={value}
        onChange={(e) => onChange(e.target.value)}
      >
        {options.map((o) => (
          <option key={o.value} value={o.value}>
            {o.label}
          </option>
        ))}
      </select>
    </label>
  );
}

export function Tabs<T extends string>({ tabs, value, onChange }: { tabs: { value: T; label: string; count?: number }[]; value: T; onChange: (v: T) => void }) {
  return (
    <div role="tablist" className="flex flex-wrap gap-1 border-b border-line">
      {tabs.map((t) => (
        <button
          key={t.value}
          role="tab"
          type="button"
          aria-selected={value === t.value}
          onClick={() => onChange(t.value)}
          className={cn(
            "-mb-px flex h-9 items-center gap-1.5 border-b-2 px-3 text-[13px] font-medium transition-colors",
            value === t.value ? "border-primary text-primary" : "border-transparent text-muted hover:text-ink",
          )}
        >
          {t.label}
          {t.count !== undefined && <span className="rounded-full bg-surface-soft px-1.5 text-[11px] tabular text-muted">{t.count}</span>}
        </button>
      ))}
    </div>
  );
}
