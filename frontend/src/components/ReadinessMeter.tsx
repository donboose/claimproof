import type { Readiness } from "../lib/types";
import { Ring, cx } from "./ui";

export function ReadinessMeter({ r }: { r: Readiness }) {
  const pct = r.required_total ? r.required_verified / r.required_total : 0;
  const docsAttached = r.documents.filter((d) => d.attached).length;
  const rows = [
    { label: "Verified", n: r.required_verified, dot: "bg-teal-500" },
    { label: "Awaiting doctor", n: r.needs_doctor_confirmation.length, dot: "bg-sky-500" },
    { label: "Missing", n: r.missing_mandatory.length, dot: "bg-amber-500" },
    ...(r.disputed.length ? [{ label: "Disputed", n: r.disputed.length, dot: "bg-rose-500" }] : []),
  ];
  return (
    <div className="flex flex-col rounded-2xl border border-line bg-panel p-4 shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
      <div className="flex items-center gap-4">
        <Ring value={pct} size={86} stroke={8} color={r.ready ? "#10b981" : "#14b8a6"}>
          <div className="text-center leading-none">
            <div className="tabular text-xl font-semibold text-slate-900">{r.required_verified}</div>
            <div className="tabular mt-0.5 text-[10px] text-slate-400">of {r.required_total}</div>
          </div>
        </Ring>
        <div className="min-w-0 flex-1">
          <div className={cx("text-[13px] font-semibold", r.ready ? "text-emerald-700" : "text-slate-800")}>{r.ready ? "Ready for pre-auth review" : "Pre-auth readiness"}</div>
          <ul className="mt-1.5 flex flex-col gap-1 text-[12px]">
            {rows.map((x) => (
              <li key={x.label} className="flex items-center gap-2 text-slate-600">
                <span className={cx("h-2 w-2 rounded-full", x.dot)} />
                {x.label}
                <span className="tabular ml-auto font-semibold text-slate-800">{x.n}</span>
              </li>
            ))}
            {r.documents.length > 0 && (
              <li className="flex items-center gap-2 text-slate-600">
                <span className={cx("h-2 w-2 rounded-sm", r.missing_documents.length ? "bg-rose-500" : "bg-emerald-500")} />
                Documents
                <span className="tabular ml-auto font-semibold text-slate-800">{docsAttached}/{r.documents.length}</span>
              </li>
            )}
          </ul>
        </div>
      </div>
      <p className="mt-3 line-clamp-3 border-t border-slate-100 pt-2 text-[11.5px] leading-relaxed text-slate-500" title={r.summary}>{r.summary}</p>
    </div>
  );
}
