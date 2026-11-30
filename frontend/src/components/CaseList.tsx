import type { CaseSummary } from "../lib/types";
import { StatusChip, cx } from "./ui";

export function CaseList({ cases, selected, onSelect }: { cases: CaseSummary[]; selected: number | null; onSelect: (id: number) => void }) {
  return (
    <ul className="flex flex-col gap-1.5">
      {cases.map((c) => (
        <li key={c.id}>
          <button
            type="button"
            onClick={() => onSelect(c.id)}
            className={cx("w-full rounded-lg border px-3 py-2.5 text-left transition-colors", selected === c.id ? "border-teal-600 bg-teal-50/60 ring-1 ring-teal-600" : "border-slate-200 bg-white hover:border-slate-300")}
          >
            <div className="flex items-center justify-between gap-2">
              <span className="text-sm font-semibold text-slate-800">Bed {c.bed_number}</span>
              <StatusChip status={c.status} />
            </div>
            <div className="mt-0.5 truncate text-xs text-slate-500">{c.patient_name ?? "—"}</div>
            <div className="mt-1 truncate text-xs text-slate-700">{c.diagnosis?.replace(" (provisional)", "") ?? <span className="text-slate-400">No diagnosis yet</span>}</div>
            <div className="mt-1.5 flex items-center gap-2 text-[11px] text-slate-500">
              {c.status === "approved_by_coordinator" ? (
                <span>Approved</span>
              ) : (
                <span className={c.pending_items ? "text-amber-700" : "text-emerald-700"}>{c.pending_items ? `${c.pending_items} pending` : "Nothing pending"}</span>
              )}
              {c.pending_questions > 0 && <span className="rounded bg-sky-50 px-1.5 text-sky-700">🩺 {c.pending_questions}</span>}
              {c.insurer_name && <span className="ml-auto truncate text-slate-400">{c.insurer_name.replace(" (mock)", "")}</span>}
            </div>
          </button>
        </li>
      ))}
    </ul>
  );
}
