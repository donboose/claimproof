import { useEffect, useState } from "react";
import { api } from "../lib/api";
import { formatDateTime } from "../lib/format";
import type { AuditEntry } from "../lib/types";
import { EmptyState } from "./ui";

const ACTOR: Record<string, string> = { coordinator: "Coordinator", doctor: "Doctor", system: "System", agent: "Agent" };
const ACTOR_CLS: Record<string, string> = { coordinator: "bg-indigo-50 text-indigo-700", doctor: "bg-teal-50 text-teal-800", system: "bg-slate-100 text-slate-600", agent: "bg-violet-50 text-violet-700" };

export function AuditLog({ caseId, version }: { caseId: number; version: string }) {
  const [rows, setRows] = useState<AuditEntry[]>([]);
  useEffect(() => {
    api.audit(caseId).then(setRows).catch(() => undefined);
  }, [caseId, version]);
  if (!rows.length) return <EmptyState>No audit entries yet.</EmptyState>;
  return (
    <div className="overflow-hidden rounded-2xl border border-line bg-white shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
      <table className="w-full text-xs">
        <thead className="bg-slate-50 text-left text-[10.5px] uppercase tracking-wider text-slate-500">
          <tr>
            <th className="px-3 py-2 font-medium">When</th>
            <th className="px-2 py-2 font-medium">Who</th>
            <th className="px-2 py-2 font-medium">Action</th>
            <th className="px-2 py-2 font-medium">Change</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((a) => (
            <tr key={a.id} className="border-t border-slate-100 align-top">
              <td className="tabular whitespace-nowrap px-3 py-1.5 font-mono text-[10.5px] text-slate-500">{formatDateTime(a.timestamp)}</td>
              <td className="whitespace-nowrap px-2 py-1.5"><span className={`rounded-md px-1.5 py-0.5 text-[10.5px] font-medium ${ACTOR_CLS[a.actor] ?? "bg-slate-100 text-slate-600"}`}>{ACTOR[a.actor] ?? a.actor}</span></td>
              <td className="px-2 py-1.5 text-slate-700">
                {a.action.replaceAll("_", " ")}
                {a.field_key && <span className="ml-1 font-mono text-[10px] text-slate-500">{a.field_key}</span>}
              </td>
              <td className="px-2 py-1.5 text-slate-600">
                {a.old_value && <span className="text-rose-700 line-through decoration-rose-300">{a.old_value}</span>}
                {a.old_value && a.new_value && " → "}
                {a.new_value && <span className="text-slate-900">{a.new_value}</span>}
                {a.source && <div className="mt-0.5 text-[10px] text-slate-400">{a.source}</div>}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
