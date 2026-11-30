import { useState } from "react";
import { ApiError, api } from "../lib/api";
import { displayValue, formatDateTime } from "../lib/format";
import type { CaseDetailT, CaseFieldT } from "../lib/types";
import { useToast } from "./Toasts";
import { SourceChip, VerificationChip, cx } from "./ui";

function SourceTooltip({ f }: { f: CaseFieldT }) {
  const ref = f.source_ref ?? {};
  if (!f.value) return null;
  const origin =
    f.source_type === "document" ? `From ${ref.document_name ?? "document"}` : f.source_type === "doctor_voice" ? "Doctor's own words" : f.source_type === "coordinator_voice" ? "Coordinator's words" : "Typed by coordinator";
  return (
    <div className="pointer-events-none absolute left-0 top-full z-30 mt-1 hidden w-80 rounded-xl border border-ink-700 bg-ink-900 p-3 text-xs text-slate-300 shadow-2xl group-hover:block">
      <div className="text-[10px] font-semibold uppercase tracking-wider text-slate-500">Provenance</div>
      <div className="mt-0.5 font-semibold text-white">{origin}</div>
      {ref.snippet && <blockquote className="mt-1.5 border-l-2 border-teal-400 pl-2 italic text-slate-300">“{ref.snippet}”</blockquote>}
      {f.confirmed_by && (
        <div className="mt-2 text-emerald-300">
          Confirmed by {f.confirmed_by} · {formatDateTime(f.confirmed_at)}
        </div>
      )}
      {!f.confirmed_by && f.requires_doctor_confirmation && <div className="mt-2 text-amber-300">Needs doctor confirmation</div>}
      <div className="mt-1 text-slate-500">Updated {formatDateTime(f.updated_at)}</div>
    </div>
  );
}

function Row({ f, caseId, onCase }: { f: CaseFieldT; caseId: number; onCase: (c: CaseDetailT) => void }) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(f.value ?? "");
  const toast = useToast();

  const save = async (confirm = false) => {
    if (!draft.trim()) return setEditing(false);
    try {
      onCase(await api.editField(caseId, f.key, draft.trim(), confirm));
      setEditing(false);
    } catch (e) {
      if (e instanceof ApiError && e.status === 409 && window.confirm(`${e.message}\n\nOverwrite?`)) return save(true);
      toast(e instanceof Error ? e.message : "Could not save", "warning");
    }
  };

  return (
    <tr className={cx("border-t border-slate-100 align-top transition-colors hover:bg-slate-50/70", f.verification_status === "missing" && f.mandatory && "bg-amber-50/40")}>
      <td className="relative w-[30%] py-2.5 pl-4 pr-2 text-[12px] text-slate-500">
        <span className={cx("absolute left-0 top-2.5 h-4 w-[3px] rounded-r", (!f.requires_doctor_confirmation && f.value && f.verification_status !== "disputed" ? "bg-teal-400" : MARK[f.verification_status]) ?? "bg-slate-200")} />
        {f.label}
        {f.mandatory && <span className="ml-0.5 text-rose-500" title="Mandatory for this insurer format">*</span>}
      </td>
      <td className="group relative py-2.5 pr-2 text-[13px] text-slate-900">
        {editing ? (
          <div className="flex gap-1">
            <input autoFocus value={draft} onChange={(e) => setDraft(e.target.value)} onKeyDown={(e) => e.key === "Enter" ? save() : e.key === "Escape" && setEditing(false)} className="w-full rounded border border-slate-300 px-2 py-1 text-sm" />
            <button type="button" className="text-xs text-teal-700" onClick={() => save()}>Save</button>
          </div>
        ) : (
          <button type="button" className="w-full cursor-text text-left" onDoubleClick={() => setEditing(true)} title="Double-click to type a correction (typed fallback)">
            {f.value ? displayValue(f.key, f.value) : <span className="text-slate-400">—</span>}
            {!f.value && f.suggestion && <span className="ml-1 text-xs text-sky-700">Suggested {f.suggestion} (doctor must confirm)</span>}
          </button>
        )}
        <SourceTooltip f={f} />
      </td>
      <td className="w-[1%] py-2.5 pr-2"><SourceChip source={f.source_type} /></td>
      <td className="w-[1%] py-2.5 pr-3 text-right"><VerificationChip status={f.verification_status} clinical={f.requires_doctor_confirmation} /></td>
    </tr>
  );
}

const MARK: Record<string, string> = { missing: "bg-slate-200", extracted_unverified: "bg-amber-400", stated_unverified: "bg-amber-400", doctor_confirmed: "bg-emerald-500", disputed: "bg-rose-500" };

export function FieldTable({ data, onCase }: { data: CaseDetailT; onCase: (c: CaseDetailT) => void }) {
  return (
    <div className="flex flex-col gap-3">
      {data.field_groups.map((g) => {
        const filled = g.fields.filter((f) => f.value).length;
        const confirmed = g.fields.filter((f) => f.verification_status === "doctor_confirmed").length;
        return (
        <div key={g.category} className="overflow-visible rounded-2xl border border-line bg-white shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
          <div className="flex items-center justify-between gap-2 rounded-t-2xl border-b border-slate-100 px-4 py-2">
            <h4 className="text-[11px] font-semibold uppercase tracking-[0.08em] text-slate-600">{g.label}</h4>
            <div className="flex items-center gap-2 text-[11px] text-slate-500">
              {g.category === "clinical" && <span className="inline-flex items-center gap-1 rounded-full bg-emerald-50 px-2 py-0.5 font-medium text-emerald-700 ring-1 ring-inset ring-emerald-200">{confirmed} doctor-confirmed</span>}
              <span className="tabular">{filled}/{g.fields.length} filled</span>
            </div>
          </div>
          <table className="w-full">
            <tbody>
              {g.fields.map((f) => (
                <Row key={`${f.key}-${f.updated_at}`} f={f} caseId={data.id} onCase={onCase} />
              ))}
            </tbody>
          </table>
        </div>
        );
      })}
      <p className="text-[11px] text-slate-400">Hover a value to see its source snippet. Double-click to type a correction; typed values are never marked verified.</p>
    </div>
  );
}
