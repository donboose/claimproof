import type { ButtonHTMLAttributes, ReactNode } from "react";
import { STATUS_LABELS } from "../lib/format";
import type { SourceType, VerificationStatus } from "../lib/types";
import { DocIcon, MicIcon, StethoscopeIcon, UserIcon } from "./icons";

export function cx(...parts: (string | false | null | undefined)[]): string {
  return parts.filter(Boolean).join(" ");
}

/** Claim stage colours, shared by chips, card accents and the pipeline. */
export const STAGE: Record<string, { dot: string; chip: string; bar: string }> = {
  draft: { dot: "bg-slate-400", chip: "bg-slate-100 text-slate-600 ring-slate-200", bar: "bg-slate-300" },
  collecting: { dot: "bg-amber-500", chip: "bg-amber-50 text-amber-800 ring-amber-200", bar: "bg-amber-400" },
  ready_for_review: { dot: "bg-teal-500", chip: "bg-teal-50 text-teal-800 ring-teal-200", bar: "bg-teal-500" },
  approved_by_coordinator: { dot: "bg-emerald-500", chip: "bg-emerald-50 text-emerald-800 ring-emerald-200", bar: "bg-emerald-500" },
  query_raised: { dot: "bg-rose-500", chip: "bg-rose-50 text-rose-700 ring-rose-200", bar: "bg-rose-500" },
  query_response_ready: { dot: "bg-sky-500", chip: "bg-sky-50 text-sky-800 ring-sky-200", bar: "bg-sky-500" },
};

export function StatusChip({ status, className }: { status: string; className?: string }) {
  const s = STAGE[status] ?? STAGE.draft;
  return (
    <span className={cx("inline-flex items-center gap-1.5 whitespace-nowrap rounded-full px-2 py-0.5 text-[11px] font-medium ring-1 ring-inset", s.chip, className)}>
      <span className={cx("h-1.5 w-1.5 rounded-full", s.dot)} />
      {STATUS_LABELS[status] ?? status}
    </span>
  );
}

const VERIFY: Record<VerificationStatus, { label: string; cls: string; dot: string }> = {
  missing: { label: "Missing", cls: "text-slate-500 ring-slate-300 bg-white", dot: "bg-transparent ring-1 ring-slate-400" },
  extracted_unverified: { label: "Unverified", cls: "text-amber-800 ring-amber-200 bg-amber-50", dot: "bg-amber-500" },
  stated_unverified: { label: "Stated · unverified", cls: "text-amber-800 ring-amber-200 bg-amber-50", dot: "bg-amber-500" },
  doctor_confirmed: { label: "Doctor-confirmed", cls: "text-emerald-800 ring-emerald-200 bg-emerald-50", dot: "bg-emerald-500" },
  disputed: { label: "Disputed", cls: "text-rose-700 ring-rose-200 bg-rose-50", dot: "bg-rose-500" },
};

export function VerificationChip({ status, clinical }: { status: VerificationStatus; clinical: boolean }) {
  const v = !clinical && status !== "missing" && status !== "disputed" ? { label: "Recorded", cls: "text-slate-600 ring-slate-200 bg-slate-50", dot: "bg-slate-400" } : VERIFY[status];
  return (
    <span className={cx("inline-flex items-center gap-1.5 whitespace-nowrap rounded-full px-2 py-0.5 text-[11px] font-medium ring-1 ring-inset", v.cls)}>
      <span className={cx("h-1.5 w-1.5 rounded-full", v.dot)} />
      {v.label}
    </span>
  );
}

const SOURCE: Record<SourceType, { label: string; icon: ReactNode; cls: string }> = {
  document: { label: "Document", icon: <DocIcon size={12} />, cls: "bg-slate-100 text-slate-700" },
  coordinator_voice: { label: "Desk voice", icon: <MicIcon size={12} />, cls: "bg-indigo-50 text-indigo-700" },
  doctor_voice: { label: "Doctor", icon: <StethoscopeIcon size={12} />, cls: "bg-teal-50 text-teal-800" },
  manual: { label: "Typed", icon: <UserIcon size={12} />, cls: "bg-slate-100 text-slate-600" },
};

export function SourceChip({ source }: { source: SourceType | null }) {
  if (!source) return <span className="text-[11px] text-slate-300">—</span>;
  const s = SOURCE[source];
  return <span className={cx("inline-flex items-center gap-1 whitespace-nowrap rounded-md px-1.5 py-0.5 text-[11px] font-medium", s.cls)}>{s.icon}{s.label}</span>;
}

type Variant = "primary" | "secondary" | "ghost" | "danger" | "agent";
const VARIANT: Record<Variant, string> = {
  primary: "bg-teal-600 text-white shadow-sm shadow-teal-900/10 hover:bg-teal-700 disabled:bg-slate-200 disabled:text-slate-400 disabled:shadow-none",
  secondary: "bg-white text-slate-700 ring-1 ring-inset ring-slate-300 hover:bg-slate-50 disabled:text-slate-400",
  ghost: "text-slate-600 hover:bg-slate-100 disabled:text-slate-300",
  danger: "bg-white text-rose-700 ring-1 ring-inset ring-rose-200 hover:bg-rose-50",
  agent: "bg-white/5 text-slate-200 ring-1 ring-inset ring-white/10 hover:bg-white/10 disabled:text-slate-500",
};

export function Button({ variant = "secondary", className, children, ...rest }: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: Variant }) {
  return (
    <button {...rest} className={cx("inline-flex items-center justify-center gap-1.5 rounded-lg px-3 py-1.5 text-sm font-medium transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-teal-500 disabled:cursor-not-allowed", VARIANT[variant], className)}>
      {children}
    </button>
  );
}

export function Card({ title, icon, actions, children, className, bodyClass }: { title?: ReactNode; icon?: ReactNode; actions?: ReactNode; children: ReactNode; className?: string; bodyClass?: string }) {
  return (
    <section className={cx("rounded-2xl border border-line bg-white shadow-[0_1px_2px_rgba(15,23,42,0.04)]", className)}>
      {(title || actions) && (
        <header className="flex items-center justify-between gap-2 border-b border-slate-100 px-4 py-2.5">
          <h3 className="flex items-center gap-2 text-[13px] font-semibold text-slate-800">
            {icon && <span className="text-slate-400">{icon}</span>}
            {title}
          </h3>
          <div className="flex items-center gap-2">{actions}</div>
        </header>
      )}
      <div className={bodyClass ?? "p-4"}>{children}</div>
    </section>
  );
}

export function Eyebrow({ children, className }: { children: ReactNode; className?: string }) {
  return <div className={cx("text-[10.5px] font-semibold uppercase tracking-[0.08em] text-slate-500", className)}>{children}</div>;
}

export function Spinner({ className }: { className?: string }) {
  return <span className={cx("inline-block h-4 w-4 animate-spin rounded-full border-2 border-current border-t-transparent", className)} aria-label="Loading" />;
}

export function EmptyState({ children, dark }: { children: ReactNode; dark?: boolean }) {
  return <p className={cx("py-6 text-center text-sm", dark ? "text-slate-500" : "text-slate-400")}>{children}</p>;
}

/** Radial progress ring; value 0..1. */
export function Ring({ value, size = 44, stroke = 5, color = "#14b8a6", track = "#e2e8f0", children }: { value: number; size?: number; stroke?: number; color?: string; track?: string; children?: ReactNode }) {
  const r = (size - stroke) / 2;
  const c = 2 * Math.PI * r;
  const v = Math.max(0, Math.min(1, value));
  return (
    <div className="relative inline-flex shrink-0 items-center justify-center" style={{ width: size, height: size }}>
      <svg width={size} height={size} className="-rotate-90" aria-hidden="true">
        <circle cx={size / 2} cy={size / 2} r={r} stroke={track} strokeWidth={stroke} fill="none" />
        <circle cx={size / 2} cy={size / 2} r={r} stroke={color} strokeWidth={stroke} fill="none" strokeLinecap="round" strokeDasharray={c} strokeDashoffset={c * (1 - v)} style={{ transition: "stroke-dashoffset 0.8s ease" }} />
      </svg>
      <div className="absolute inset-0 flex items-center justify-center">{children}</div>
    </div>
  );
}

const AVATAR = ["from-teal-500 to-cyan-600", "from-indigo-500 to-violet-600", "from-rose-500 to-orange-500", "from-sky-500 to-blue-600", "from-emerald-500 to-teal-600", "from-fuchsia-500 to-purple-600"];

export function Avatar({ name, size = 36, className }: { name: string | null | undefined; size?: number; className?: string }) {
  const n = (name ?? "?").replace(/^Dr\.?\s*/, "");
  const initials = n.split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0]).join("").toUpperCase() || "?";
  const hue = [...n].reduce((a, ch) => a + ch.charCodeAt(0), 0) % AVATAR.length;
  return (
    <span className={cx("inline-flex shrink-0 items-center justify-center rounded-full bg-gradient-to-br font-semibold text-white", AVATAR[hue], className)} style={{ width: size, height: size, fontSize: size * 0.36 }} aria-hidden="true">
      {initials}
    </span>
  );
}
