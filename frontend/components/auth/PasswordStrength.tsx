import { cn } from "@/lib/utils";

type Level = { score: 1 | 2 | 3; label: string; tip: string };

/** Rough strength from length and variety; it guides, the server still only requires 8 characters. */
export function passwordLevel(password: string): Level {
  let points = 0;
  if (password.length >= 8) points += 1;
  if (password.length >= 12) points += 1;
  if (/[a-zA-Z]/.test(password) && /\d/.test(password)) points += 1;
  if (/[^a-zA-Z0-9]/.test(password) || (/[a-z]/.test(password) && /[A-Z]/.test(password))) points += 1;

  if (password.length < 8 || points <= 1) {
    return { score: 1, label: "Weak", tip: password.length < 8 ? "Use at least 8 characters" : "Add numbers or symbols" };
  }
  if (points <= 2) return { score: 2, label: "Okay", tip: "Add a number, symbol or more length" };
  return { score: 3, label: "Strong", tip: "Good password" };
}

const tone = {
  1: { bar: "bg-danger", text: "text-danger" },
  2: { bar: "bg-warning", text: "text-warning" },
  3: { bar: "bg-success", text: "text-success" },
} as const;

export function PasswordStrength({ password }: { password: string }) {
  if (!password) return null;
  const level = passwordLevel(password);
  const colors = tone[level.score];

  return (
    <div className="flex flex-col gap-1.5" aria-live="polite">
      <div className="grid grid-cols-3 gap-1.5" aria-hidden="true">
        {[1, 2, 3].map((step) => (
          <span
            key={step}
            className={cn(
              "h-1.5 rounded-full transition-colors duration-200 ease-out-soft",
              step <= level.score ? colors.bar : "bg-line",
            )}
          />
        ))}
      </div>
      <p className="flex items-center justify-between text-[12px]">
        <span className={cn("font-medium", colors.text)}>{level.label}</span>
        <span className="text-muted">{level.tip}</span>
      </p>
    </div>
  );
}
