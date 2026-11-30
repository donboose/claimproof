import type { ButtonHTMLAttributes, ReactNode } from "react";
import { STATUS_LABELS } from "../lib/format";
import type { SourceType, VerificationStatus } from "../lib/types";

export function cx(...parts: (string | false | null | undefined)[]): string {
  return parts.filter(Boolean).join(" ");
}

const CASE_STATUS_STYLE: Record<string, string> = {
  draft: "bg-slate-100 text-slate-600",
  collecting: "bg-amber-50 text-amber-800 ring-amber-200",
  ready_for_review: "bg-teal-50 text-teal-800 ring-teal-200",
  approved_by_coordinator: "bg-emerald-600 text-white ring-emerald-600",
  query_raised: "bg-rose-50 text-rose-700 ring-rose-200",
  query_response_ready: "bg-sky-50 text-sky-800 ring-sky-200",
};

export function StatusChip({ status }: { status: string }) {
  return <span className={cx("inline-flex items-center rounded-full px-2 py-0.5 text-[11px] font-medium ring-1 ring-inset ring-transparent whitespace-nowrap", CASE_STATUS_STYLE[status])}>{STATUS_LABELS[status] ?? status}</span>;
}

const VERIFY: Record<VerificationStatus, { label: string; cls: string }> = {
  missing: { label: "Missing", cls: "bg-white text-slate-500 ring-slate-300 ring-dashed" },
  extracted_unverified: { label: "Extracted – unverified", cls: "bg-amber-50 text-amber-800 ring-amber-200" },
  stated_unverified: { label: "Stated – unverified", cls: "bg-amber-50 text-amber-800 ring-amber-200" },
  doctor_confirmed: { label: "Doctor-confirmed", cls: "bg-emerald-50 text-emerald-800 ring-emerald-200" },
  disputed: { label: "Disputed", cls: "bg-rose-50 text-rose-700 ring-rose-200" },
};

export function VerificationChip({ status, clinical }: { status: VerificationStatus; clinical: boolean }) {
  const v = !clinical && status !== "missing" && status !== "disputed" ? { label: "Recorded", cls: "bg-slate-50 text-slate-600 ring-slate-200" } : VERIFY[status];
  return <span className={cx("inline-flex items-center rounded-full px-2 py-0.5 text-[11px] font-medium ring-1 ring-inset whitespace-nowrap", v.cls)}>{v.label}</span>;
}

const SOURCE: Record<SourceType, string> = {
  document: "📄 Document",
  coordinator_voice: "🎙 Coordinator",
  doctor_voice: "🩺 Doctor",
  manual: "⌨ Manual",
};

export function SourceChip({ source }: { source: SourceType | null }) {
  if (!source) return <span className="text-[11px] text-slate-400">—</span>;
  return <span className="inline-flex items-center whitespace-nowrap rounded-md bg-slate-100 px-1.5 py-0.5 text-[11px] text-slate-700">{SOURCE[source]}</span>;
}

type Variant = "primary" | "secondary" | "ghost" | "danger";
const VARIANT: Record<Variant, string> = {
  primary: "bg-teal-700 text-white hover:bg-teal-800 disabled:bg-slate-200 disabled:text-slate-400",
  secondary: "bg-white text-slate-700 ring-1 ring-inset ring-slate-300 hover:bg-slate-50 disabled:text-slate-400",
  ghost: "text-slate-600 hover:bg-slate-100 disabled:text-slate-300",
  danger: "bg-white text-rose-700 ring-1 ring-inset ring-rose-200 hover:bg-rose-50",
};

export function Button({ variant = "secondary", className, children, ...rest }: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: Variant }) {
  return (
    <button {...rest} className={cx("inline-flex items-center justify-center gap-1.5 rounded-lg px-3 py-1.5 text-sm font-medium transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-teal-600 disabled:cursor-not-allowed", VARIANT[variant], className)}>
      {children}
    </button>
  );
}

export function Card({ title, actions, children, className }: { title?: ReactNode; actions?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <section className={cx("rounded-xl border border-slate-200 bg-white", className)}>
      {(title || actions) && (
        <header className="flex items-center justify-between gap-2 border-b border-slate-100 px-4 py-2.5">
          <h3 className="text-sm font-semibold text-slate-800">{title}</h3>
          <div className="flex items-center gap-2">{actions}</div>
        </header>
      )}
      <div className="p-4">{children}</div>
    </section>
  );
}

export function Spinner({ className }: { className?: string }) {
  return <span className={cx("inline-block h-4 w-4 animate-spin rounded-full border-2 border-current border-t-transparent", className)} aria-label="Loading" />;
}

export function EmptyState({ children }: { children: ReactNode }) {
  return <p className="py-6 text-center text-sm text-slate-400">{children}</p>;
}
