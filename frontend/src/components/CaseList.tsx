import { useState } from "react";
import { formatINR } from "../lib/format";
import type { AdmittedPatient, CaseSummary } from "../lib/types";
import { PlusIcon, StethoscopeIcon } from "./icons";
import { Avatar, Eyebrow, Ring, STAGE, StatusChip, cx } from "./ui";

const FILTERS: { id: string; label: string; match: (c: CaseSummary) => boolean }[] = [
  { id: "all", label: "All", match: () => true },
  { id: "open", label: "Active", match: (c) => c.status === "collecting" || c.status === "draft" || c.status === "query_raised" },
  { id: "ready", label: "Ready", match: (c) => c.status === "ready_for_review" || c.status === "query_response_ready" },
  { id: "done", label: "Done", match: (c) => c.status === "approved_by_coordinator" },
];

function CaseCard({ c, active, onSelect }: { c: CaseSummary; active: boolean; onSelect: () => void }) {
  const pct = c.required_total ? c.required_verified / c.required_total : 0;
  const stage = STAGE[c.status] ?? STAGE.draft;
  return (
    <button
      type="button"
      onClick={onSelect}
      className={cx(
        "group relative w-full overflow-hidden rounded-xl border bg-panel px-3 py-2.5 pl-4 text-left transition-all",
        active ? "border-teal-500 shadow-[0_0_0_3px_rgba(20,184,166,0.15)]" : "border-line hover:border-slate-300 hover:shadow-sm",
      )}
    >
      <span className={cx("absolute inset-y-0 left-0 w-1", stage.bar)} />
      <div className="flex items-start gap-2.5">
        <Avatar name={c.patient_name} size={34} />
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-1.5">
            <span className="rounded bg-slate-900 px-1.5 py-px font-mono text-[10.5px] font-semibold text-slate-50"><span className="sr-only">Bed </span>{c.bed_number}</span>
            <span className="truncate text-[13px] font-semibold text-slate-900">{c.patient_name ?? "Unknown"}</span>
          </div>
          <div className="mt-0.5 truncate text-xs text-slate-600">{c.diagnosis?.replace(" (provisional)", "").replace(/^\?\s*/, "") ?? <span className="text-slate-400">No diagnosis yet</span>}</div>
        </div>
        <Ring value={pct} size={36} stroke={4} color={c.status === "approved_by_coordinator" ? "#10b981" : pct >= 1 ? "#14b8a6" : "#f59e0b"}>
          <span className="tabular text-[9.5px] font-semibold text-slate-700">{Math.round(pct * 100)}</span>
        </Ring>
      </div>
      <div className="mt-2 flex items-center gap-1.5 text-[11px]">
        <StatusChip status={c.status} />
        {c.pending_questions > 0 && (
          <span className="inline-flex items-center gap-1 rounded-full bg-sky-50 px-1.5 py-0.5 font-medium text-sky-700 ring-1 ring-inset ring-sky-200" title="Open doctor questions">
            <StethoscopeIcon size={11} />{c.pending_questions}
          </span>
        )}
        <span className="ml-auto tabular font-medium text-slate-700">{c.estimated_cost ? formatINR(c.estimated_cost) : <span className="text-slate-300">₹ —</span>}</span>
      </div>
      {c.insurer_name && <div className="mt-1 truncate text-[10.5px] text-slate-400">{c.insurer_name.replace(" (mock)", "")}{c.doctor ? ` · ${c.doctor.split(",")[0]}` : ""}</div>}
    </button>
  );
}

export function CaseList({ cases, selected, onSelect, admitted = [], onOpen }: { cases: CaseSummary[]; selected: number | null; onSelect: (id: number) => void; admitted?: AdmittedPatient[]; onOpen?: (bed: string) => void }) {
  const [filter, setFilter] = useState("all");
  const f = FILTERS.find((x) => x.id === filter) ?? FILTERS[0];
  const shown = cases.filter(f.match);
  const fresh = admitted.filter((p) => !p.case_id);
  return (
    <div className="flex flex-col gap-3">
      <div className="flex gap-1 rounded-lg bg-slate-100 p-0.5 text-[11.5px]">
        {FILTERS.map((x) => {
          const n = cases.filter(x.match).length;
          return (
            <button key={x.id} onClick={() => setFilter(x.id)} aria-pressed={filter === x.id} className={cx("flex-1 whitespace-nowrap rounded-md px-1 py-1 font-medium transition-colors", filter === x.id ? "bg-panel text-slate-900 shadow-sm" : "text-slate-500 hover:text-slate-700")}>
              {x.label} <span className="tabular text-slate-400">{n}</span>
            </button>
          );
        })}
      </div>
      <ul className="flex flex-col gap-2">
        {shown.map((c) => (
          <li key={c.id}>
            <CaseCard c={c} active={selected === c.id} onSelect={() => onSelect(c.id)} />
          </li>
        ))}
        {shown.length === 0 && <li className="py-3 text-center text-xs text-slate-400">No claims in this stage.</li>}
      </ul>
      {fresh.length > 0 && onOpen && (
        <div>
          <div className="flex items-center justify-between px-0.5 pb-1.5 pt-2">
            <Eyebrow>Admitted · no claim yet</Eyebrow>
            <span className="tabular text-[11px] text-slate-400">{fresh.length}</span>
          </div>
          <ul className="flex flex-col divide-y divide-slate-100 overflow-hidden rounded-xl border border-line bg-panel" data-testid="admitted-list">
            {fresh.map((p) => (
              <li key={p.bed}>
                <button type="button" title={`Say “create a cashless case for bed ${p.bed}”`} onClick={() => onOpen(p.bed)} className="group flex w-full items-center gap-2.5 px-3 py-2 text-left hover:bg-teal-50/50">
                  <span className="w-9 shrink-0 font-mono text-[11px] font-semibold text-slate-500">{p.bed}</span>
                  <div className="min-w-0 flex-1">
                    <div className="truncate text-[12.5px] font-medium text-slate-800">{p.name} <span className="font-normal text-slate-400">{p.age}{p.gender[0]}</span></div>
                    <div className="truncate text-[11px] text-slate-500">{p.diagnosis}</div>
                  </div>
                  <span className="hidden items-center gap-0.5 rounded-md bg-teal-600 px-1.5 py-0.5 text-[10.5px] font-medium text-white group-hover:inline-flex"><PlusIcon size={11} />Claim</span>
                  <span className="text-[10.5px] text-slate-400 group-hover:hidden">{p.ward}</span>
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
