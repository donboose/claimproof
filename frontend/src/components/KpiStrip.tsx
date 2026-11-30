import type { ReactNode } from "react";
import { formatINR } from "../lib/format";
import type { AgentStats, CaseSummary } from "../lib/types";
import { BedIcon, CardIcon, CheckIcon, ClockIcon, ShieldIcon, SparkIcon, StethoscopeIcon } from "./icons";
import { cx } from "./ui";

function Tile({ icon, label, value, sub, tint, children }: { icon: ReactNode; label: string; value: ReactNode; sub?: ReactNode; tint: string; children?: ReactNode }) {
  return (
    <div className="flex min-w-0 items-center gap-3 rounded-xl border border-line bg-panel px-3.5 py-2.5 shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
      <span className={cx("flex h-9 w-9 shrink-0 items-center justify-center rounded-lg", tint)}>{icon}</span>
      <div className="min-w-0">
        <div className="truncate text-[10.5px] font-semibold uppercase tracking-[0.06em] text-slate-500">{label}</div>
        <div className="tabular truncate text-lg font-semibold leading-tight text-slate-900">{value}</div>
        {sub && <div className="truncate text-[11px] text-slate-500 [@media(max-height:820px)]:hidden">{sub}</div>}
      </div>
      {children}
    </div>
  );
}

export function KpiStrip({ cases, admitted, stats }: { cases: CaseSummary[]; admitted: number; stats: AgentStats | null }) {
  const open = cases.filter((c) => c.status !== "approved_by_coordinator");
  const awaitingDoctor = cases.reduce((n, c) => n + c.pending_questions, 0);
  const ready = cases.filter((c) => c.status === "ready_for_review" || c.status === "query_response_ready").length;
  const approved = cases.filter((c) => c.status === "approved_by_coordinator").length;
  const pipeline = open.reduce((n, c) => n + (c.estimated_cost ?? 0), 0);
  const approvedValue = cases.filter((c) => c.status === "approved_by_coordinator").reduce((n, c) => n + (c.estimated_cost ?? 0), 0);
  return (
    <div className="grid shrink-0 grid-cols-6 gap-3 px-4 pt-3">
      <Tile icon={<BedIcon size={18} />} tint="bg-slate-100 text-slate-600" label="Admitted" value={admitted} sub={`${cases.length} with a cashless claim`} />
      <Tile icon={<ClockIcon size={18} />} tint="bg-amber-50 text-amber-600" label="In progress" value={open.length - ready} sub="collecting details" />
      <Tile icon={<StethoscopeIcon size={18} />} tint="bg-sky-50 text-sky-600" label="Awaiting doctor" value={awaitingDoctor} sub="open voice questions" />
      <Tile icon={<CheckIcon size={18} />} tint="bg-teal-50 text-teal-600" label="Ready · Approved" value={<>{ready} <span className="text-slate-300">/</span> {approved}</>} sub={approvedValue ? `${formatINR(approvedValue)} approved` : "for coordinator review"} />
      <Tile icon={<CardIcon size={18} />} tint="bg-indigo-50 text-indigo-600" label="Claim value in prep" value={formatINR(pipeline)} sub="estimates, open claims" />
      <div className="flex min-w-0 items-center gap-3 rounded-xl border border-indigo-200 bg-indigo-50 px-3.5 py-2.5 text-slate-900">
        <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-gradient-to-br from-teal-400 to-indigo-500 text-white"><SparkIcon size={18} /></span>
        <div className="min-w-0 flex-1">
          <div className="truncate text-[10.5px] font-semibold uppercase tracking-[0.06em] text-indigo-700">Agent activity</div>
          {stats && stats.turns ? (
            <>
              <div className="tabular truncate text-lg font-semibold leading-tight">{stats.tool_calls} <span className="text-xs font-normal text-slate-400">tool calls · {((stats.p50_ms ?? 0) / 1000).toFixed(1)}s p50</span></div>
              <div className="flex items-center gap-1 truncate text-[11px] text-slate-400"><ShieldIcon size={11} className="text-emerald-500" />{stats.guarded} held by guardrails</div>
            </>
          ) : (
            <div className="text-sm text-slate-400">No agent turns yet</div>
          )}
        </div>
      </div>
    </div>
  );
}
