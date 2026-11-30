import { useEffect, useState } from "react";
import { AuditLog } from "../components/AuditLog";
import { DocumentPanel } from "../components/DocumentPanel";
import { DoctorQuestions } from "../components/DoctorQuestions";
import { FieldTable } from "../components/FieldTable";
import { CheckIcon, DownloadIcon, ShieldIcon } from "../components/icons";
import { ConfirmModal } from "../components/Modal";
import { ReadinessMeter } from "../components/ReadinessMeter";
import { TPAPanel } from "../components/TPAPanel";
import { useToast } from "../components/Toasts";
import { Button, StatusChip, cx } from "../components/ui";
import { api } from "../lib/api";
import { formatDate, formatDateTime } from "../lib/format";
import type { CaseDetailT } from "../lib/types";

type Tab = "fields" | "documents" | "doctor" | "tpa" | "audit";

interface Props {
  data: CaseDetailT;
  onCase: (c: CaseDetailT) => void;
  onAgentText: (text: string, hi?: string) => void;
}

export function CaseDetail({ data, onCase, onAgentText }: Props) {
  const [tab, setTab] = useState<Tab>("fields");
  const [confirm, setConfirm] = useState<"generate" | "approve" | null>(null);
  const [busy, setBusy] = useState(false);
  const toast = useToast();
  const r = data.readiness;
  const pkg = data.generated.find((g) => g.kind === "package");
  const openQuestions = data.questions.filter((q) => q.status !== "confirmed").length;

  const act = async () => {
    if (!confirm) return;
    setBusy(true);
    try {
      const res = confirm === "generate" ? await api.generate(data.id) : await api.approve(data.id);
      onCase(res);
      toast(confirm === "generate" ? "Pre-auth draft package generated." : "Marked as coordinator approved. Submit through your TPA portal.", "success");
    } catch (e) {
      toast(e instanceof Error ? e.message : "Action failed", "warning");
    } finally {
      setBusy(false);
      setConfirm(null);
    }
  };

  const tabs: { id: Tab; label: string; badge?: number }[] = [
    { id: "fields", label: "Fields" },
    { id: "documents", label: "Documents", badge: r.missing_documents.length || undefined },
    { id: "doctor", label: "Doctor", badge: openQuestions || undefined },
    { id: "tpa", label: "TPA query", badge: data.tpa_queries.filter((q) => q.status !== "response_ready").length || undefined },
    { id: "audit", label: "Audit log" },
  ];

  return (
    <div className="flex h-full flex-col">
      <div className="border-b border-slate-200 bg-white px-5 pb-4 pt-4">
        <div className="flex items-start justify-between gap-4">
          <div>
            <div className="flex items-center gap-2">
              <h2 className="text-lg font-semibold text-slate-900">Bed {data.bed_number} · {data.patient_name ?? "Unknown patient"}</h2>
              <StatusChip status={data.status} />
            </div>
            <p className="mt-0.5 text-sm text-slate-500">
              {[data.age && `${data.age} y`, data.gender, data.policy_number, data.created_at && `Opened ${formatDate(data.created_at)}`].filter(Boolean).join(" · ")}
            </p>
            <div className="mt-1 flex items-center gap-2 text-xs">
              {data.format ? (
                <>
                  <span className="font-medium text-slate-700">{data.format.name}</span>
                  <span className="rounded bg-violet-50 px-1.5 py-0.5 text-[10px] font-medium uppercase tracking-wide text-violet-700">Mock insurer format (demo)</span>
                </>
              ) : (
                <InsurerPicker caseId={data.id} onCase={onCase} />
              )}
            </div>
          </div>
          <div className="flex shrink-0 flex-col items-end gap-2">
            <div className="flex gap-2">
              <Button variant="primary" disabled={!r.ready || busy} onClick={() => setConfirm("generate")} title={r.ready ? "" : "Enabled once every required field is verified and documents are attached"} data-testid="generate">
                Generate pre-auth draft
              </Button>
              <Button disabled={!r.ready || !data.package_generated_at || data.status === "approved_by_coordinator"} onClick={() => setConfirm("approve")} data-testid="approve">
                <ShieldIcon size={16} /> Coordinator approve
              </Button>
            </div>
            {pkg && data.package_generated_at ? (
              <a href={`/api/cases/${data.id}/package`} className="inline-flex items-center gap-1 text-sm font-medium text-teal-700 hover:underline" data-testid="download">
                <DownloadIcon size={16} /> Download PDF package
              </a>
            ) : pkg ? (
              <span className="text-xs text-amber-700">Package outdated after changes — regenerate</span>
            ) : null}
          </div>
        </div>
        {data.status === "approved_by_coordinator" && (
          <div className="mt-3 flex items-center gap-2 rounded-lg bg-emerald-50 px-3 py-2 text-sm text-emerald-900">
            <CheckIcon size={16} /> Coordinator approved {formatDateTime(data.approved_at)}. Submit it through your existing TPA portal — ClaimProof never submits.
          </div>
        )}
        <div className="mt-4"><ReadinessMeter r={r} /></div>
        <p className="mt-2 text-xs text-slate-500">{r.summary}</p>
      </div>
      <nav className="flex gap-1 border-b border-slate-200 bg-white px-4" role="tablist">
        {tabs.map((t) => (
          <button key={t.id} role="tab" aria-selected={tab === t.id} onClick={() => setTab(t.id)} className={cx("relative -mb-px border-b-2 px-3 py-2 text-sm font-medium", tab === t.id ? "border-teal-700 text-teal-800" : "border-transparent text-slate-500 hover:text-slate-700")}>
            {t.label}
            {t.badge ? <span className="ml-1.5 rounded-full bg-rose-100 px-1.5 text-[10px] text-rose-700">{t.badge}</span> : null}
          </button>
        ))}
      </nav>
      <div className="flex-1 overflow-y-auto bg-slate-50/60 p-4">
        {tab === "fields" && <FieldTable data={data} onCase={onCase} />}
        {tab === "documents" && <DocumentPanel data={data} onCase={onCase} onAgentText={onAgentText} />}
        {tab === "doctor" && <DoctorQuestions questions={data.questions} />}
        {tab === "tpa" && <TPAPanel data={data} onCase={onCase} onAgentText={onAgentText} />}
        {tab === "audit" && <AuditLog caseId={data.id} version={data.updated_at} />}
        {data.generated.length > 0 && tab === "fields" && (
          <div className="mt-4 rounded-lg border border-slate-200 bg-white p-3">
            <h4 className="text-xs font-semibold uppercase tracking-wide text-slate-500">Generated drafts</h4>
            <ul className="mt-2 flex flex-wrap gap-2">
              {data.generated.map((g) => (
                <li key={g.id}>
                  <a href={`/api/cases/${data.id}/files/${g.id}`} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 rounded-md bg-slate-50 px-2 py-1 text-xs text-teal-800 ring-1 ring-slate-200 hover:bg-slate-100">
                    <DownloadIcon size={13} /> {g.filename}
                  </a>
                </li>
              ))}
            </ul>
          </div>
        )}
      </div>
      {confirm && (
        <ConfirmModal
          title={confirm === "generate" ? "Generate the pre-auth draft package?" : "Approve this pre-authorisation draft?"}
          confirmLabel={confirm === "generate" ? "Yes, generate" : "Yes, I approve"}
          onConfirm={act}
          onCancel={() => setConfirm(null)}
          busy={busy}
        >
          {confirm === "generate"
            ? `ClaimProof will create the ${data.format?.name ?? ""} form draft, the document checklist and the source appendix, merged with the attached documents. Nothing is submitted.`
            : "You confirm you've reviewed the draft. ClaimProof does not submit anything: submit it through your existing TPA portal. ClaimProof does not make coverage decisions."}
        </ConfirmModal>
      )}
    </div>
  );
}

function InsurerPicker({ caseId, onCase }: { caseId: number; onCase: (c: CaseDetailT) => void }) {
  const [formats, setFormats] = useState<{ id: string; name: string }[]>([]);
  useEffect(() => {
    api.formats().then(setFormats).catch(() => setFormats([]));
  }, []);
  return (
    <label className="flex items-center gap-1.5 text-slate-500">
      Insurer:
      <select className="rounded border border-slate-300 bg-white px-1.5 py-0.5 text-xs text-slate-700" defaultValue="" onChange={(e) => e.target.value && api.setInsurer(caseId, e.target.value).then(onCase)}>
        <option value="">Say it, or choose…</option>
        {formats.map((f) => (
          <option key={f.id} value={f.id}>{f.name}</option>
        ))}
      </select>
    </label>
  );
}
