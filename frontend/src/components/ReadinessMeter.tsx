import type { Readiness } from "../lib/types";
import { cx } from "./ui";

export function ReadinessMeter({ r }: { r: Readiness }) {
  const pct = r.required_total ? Math.round((r.required_verified / r.required_total) * 100) : 0;
  const docsAttached = r.documents.filter((d) => d.attached).length;
  return (
    <div>
      <div className="flex items-baseline justify-between">
        <span className="text-sm font-semibold text-slate-800">{r.ready ? "Ready for pre-authorisation review" : "Readiness"}</span>
        <span className="text-sm tabular-nums text-slate-600">
          <strong className="text-slate-900">{r.required_verified}</strong> of {r.required_total} required fields verified
        </span>
      </div>
      <div className="mt-2 h-2.5 overflow-hidden rounded-full bg-slate-100" role="progressbar" aria-valuenow={pct} aria-valuemin={0} aria-valuemax={100}>
        <div className={cx("h-full rounded-full transition-all duration-700", r.ready ? "bg-emerald-500" : "bg-teal-600")} style={{ width: `${pct}%` }} />
      </div>
      <div className="mt-2 flex flex-wrap gap-1.5 text-[11px]">
        {r.missing_mandatory.length > 0 && <span className="rounded-full bg-amber-50 px-2 py-0.5 text-amber-800">{r.missing_mandatory.length} missing</span>}
        {r.needs_doctor_confirmation.length > 0 && <span className="rounded-full bg-sky-50 px-2 py-0.5 text-sky-800">{r.needs_doctor_confirmation.length} awaiting doctor</span>}
        {r.disputed.length > 0 && <span className="rounded-full bg-rose-50 px-2 py-0.5 text-rose-700">{r.disputed.length} disputed</span>}
        {r.documents.length > 0 && (
          <span className={cx("rounded-full px-2 py-0.5", r.missing_documents.length ? "bg-rose-50 text-rose-700" : "bg-emerald-50 text-emerald-800")}>
            Documents {docsAttached}/{r.documents.length}
          </span>
        )}
      </div>
    </div>
  );
}
