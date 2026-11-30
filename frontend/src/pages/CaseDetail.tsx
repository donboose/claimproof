import { useEffect, useState } from "react";
import { AuditLog } from "../components/AuditLog";
import { DocumentPanel } from "../components/DocumentPanel";
import { DoctorQuestions } from "../components/DoctorQuestions";
import { FieldTable } from "../components/FieldTable";
import { BedIcon, CheckIcon, DownloadIcon, LayersIcon, PulseIcon, ShieldIcon } from "../components/icons";
import { ConfirmModal } from "../components/Modal";
import { ReadinessMeter } from "../components/ReadinessMeter";
import { TPAPanel } from "../components/TPAPanel";
import { useToast } from "../components/Toasts";
import { Avatar, Button, Card, StatusChip, cx } from "../components/ui";
import { api } from "../lib/api";
import { formatDate, formatDateTime, formatINR } from "../lib/format";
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
      <div className="min-h-0 flex-1 overflow-y-auto">
        <div className="flex flex-col gap-3 p-4">
          <PatientHeader data={data} />
          <div className="flex flex-wrap items-center gap-2">
            <Button variant="primary" disabled={!r.ready || busy} onClick={() => setConfirm("generate")} title={r.ready ? "" : "Enabled once every required field is verified and documents are attached"} data-testid="generate">
              <LayersIcon size={15} /> Generate pre-auth draft
            </Button>
            <Button disabled={!r.ready || !data.package_generated_at || data.status === "approved_by_coordinator"} onClick={() => setConfirm("approve")} data-testid="approve">
              <ShieldIcon size={15} /> Coordinator approve
            </Button>
            {pkg && data.package_generated_at ? (
              <a href={`/api/cases/${data.id}/package`} className="ml-auto inline-flex items-center gap-1.5 rounded-lg bg-indigo-50 px-3 py-1.5 text-sm font-medium text-indigo-700 ring-1 ring-inset ring-indigo-200 hover:bg-indigo-100" data-testid="download">
                <DownloadIcon size={15} /> Download PDF package
              </a>
            ) : pkg ? (
              <span className="ml-auto text-xs text-amber-700">Package outdated after changes · regenerate</span>
            ) : (
              <span className="ml-auto text-[11px] text-slate-400">Or just say it: “generate the pre-auth form”</span>
            )}
          </div>
          {data.status === "approved_by_coordinator" && (
            <div className="flex items-center gap-2 rounded-xl bg-emerald-50 px-3 py-2 text-sm text-emerald-900 ring-1 ring-inset ring-emerald-200">
              <CheckIcon size={16} /> Coordinator approved {formatDateTime(data.approved_at)}. Submit it through your existing TPA portal; ClaimProof never submits.
            </div>
          )}
          <div className="grid grid-cols-[1.1fr_1fr] gap-3">
            <PolicyCard data={data} onCase={onCase} />
            <ReadinessMeter r={r} />
          </div>
          <ClaimPipeline data={data} />

          <nav className="sticky top-0 z-10 -mx-4 flex gap-1 border-b border-line bg-canvas/95 px-4 pt-1 backdrop-blur" role="tablist">
            {tabs.map((t) => (
              <button key={t.id} role="tab" aria-selected={tab === t.id} onClick={() => setTab(t.id)} className={cx("relative -mb-px flex items-center gap-1.5 border-b-2 px-3 py-2 text-[13px] font-medium transition-colors", tab === t.id ? "border-teal-600 text-slate-900" : "border-transparent text-slate-500 hover:text-slate-700")}>
                {t.label}
                {t.badge ? <span className="tabular rounded-full bg-rose-500 px-1.5 text-[10px] font-semibold text-white">{t.badge}</span> : null}
              </button>
            ))}
          </nav>
          <div>
            {tab === "fields" && <FieldTable data={data} onCase={onCase} />}
            {tab === "documents" && <DocumentPanel data={data} onCase={onCase} onAgentText={onAgentText} />}
            {tab === "doctor" && <DoctorQuestions questions={data.questions} />}
            {tab === "tpa" && <TPAPanel data={data} onCase={onCase} onAgentText={onAgentText} />}
            {tab === "audit" && <AuditLog caseId={data.id} version={data.updated_at} />}
            {data.generated.length > 0 && tab === "fields" && (
              <Card className="mt-3" title="Generated drafts" icon={<DownloadIcon size={14} />}>
                <ul className="flex flex-wrap gap-2">
                  {data.generated.map((g) => (
                    <li key={g.id}>
                      <a href={`/api/cases/${data.id}/files/${g.id}`} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 rounded-md bg-slate-50 px-2 py-1 font-mono text-[11px] text-indigo-700 ring-1 ring-slate-200 hover:bg-slate-100">
                        <DownloadIcon size={12} /> {g.filename}
                      </a>
                    </li>
                  ))}
                </ul>
              </Card>
            )}
          </div>
        </div>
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

function PatientHeader({ data }: { data: CaseDetailT }) {
  const meta = [
    data.age && `${data.age} y`,
    data.gender,
    data.ward,
    data.doctor?.split(",")[0],
    data.created_at && `Opened ${formatDate(data.created_at)}`,
  ].filter(Boolean);
  return (
    <div className="flex items-center gap-3.5 rounded-2xl border border-line bg-panel p-4 shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
      <Avatar name={data.patient_name} size={48} />
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-center gap-2">
          <span className="inline-flex items-center gap-1 rounded-md bg-slate-900 px-1.5 py-0.5 font-mono text-[11px] font-semibold text-slate-50"><BedIcon size={12} /><span className="sr-only">Bed </span>{data.bed_number}</span>
          <h2 className="text-lg font-semibold tracking-tight text-slate-900">{data.patient_name ?? "Unknown patient"}</h2>
          <StatusChip status={data.status} />
        </div>
        <div className="mt-0.5 text-[12.5px] text-slate-500">{meta.join(" · ")}</div>
        {data.diagnosis && (
          <div className="mt-1.5 inline-flex items-center gap-1.5 rounded-md bg-rose-50 px-2 py-0.5 text-[12px] font-medium text-rose-800 ring-1 ring-inset ring-rose-100">
            <PulseIcon size={13} /> {data.diagnosis.replace(" (provisional)", "").replace(/^\?\s*/, "")}
            <span className="font-normal text-rose-500">provisional</span>
          </div>
        )}
      </div>
    </div>
  );
}

function PolicyCard({ data, onCase }: { data: CaseDetailT; onCase: (c: CaseDetailT) => void }) {
  const stay = data.stay_days;
  return (
    <div className="relative overflow-hidden rounded-2xl bg-gradient-to-br from-indigo-600 via-violet-600 to-teal-500 p-4 text-white shadow-lg shadow-indigo-500/20">
      <div className="pointer-events-none absolute -right-10 -top-12 h-40 w-40 rounded-full bg-white/10" />
      <div className="pointer-events-none absolute -bottom-16 right-10 h-40 w-40 rounded-full bg-white/5" />
      <div className="relative flex items-start justify-between">
        <div>
          <div className="text-[10px] font-semibold uppercase tracking-[0.14em] text-white/70">Cashless pre-authorisation</div>
          <div className="mt-0.5 text-[15px] font-semibold">{data.format ? data.format.name.replace(" (mock)", "") : "Insurer not set"}</div>
        </div>
        <span className="rounded bg-white/15 px-1.5 py-0.5 text-[9.5px] font-semibold uppercase tracking-wider">{data.format ? "Mock format" : "Pending"}</span>
      </div>
      <div className="relative mt-4 font-mono text-[17px] tracking-[0.08em]">{data.policy_number ?? "•••• •••• ••••"}</div>
      <div className="relative mt-3 grid grid-cols-3 gap-2 text-[11px]">
        <div>
          <div className="text-white/60">Estimate</div>
          <div className="tabular text-sm font-semibold">{data.estimated_cost ? formatINR(data.estimated_cost) : "—"}</div>
        </div>
        <div>
          <div className="text-white/60">Stay</div>
          <div className="tabular text-sm font-semibold">{stay ? `${stay} day${stay === 1 ? "" : "s"}` : "—"}</div>
        </div>
        <div>
          <div className="text-white/60">Member</div>
          <div className="truncate text-sm font-semibold">{data.patient_name?.split(" ")[0] ?? "—"}</div>
        </div>
      </div>
      {!data.format && <div className="relative mt-3 rounded-lg bg-panel/95 px-2 py-1.5"><InsurerPicker caseId={data.id} onCase={onCase} /></div>}
    </div>
  );
}

function ClaimPipeline({ data }: { data: CaseDetailT }) {
  const r = data.readiness;
  const anyConfirmed = data.field_groups.some((g) => g.fields.some((f) => f.verification_status === "doctor_confirmed"));
  const steps = [
    { label: "Claim opened", done: true },
    { label: "Records read", done: data.documents.length > 0 || r.documents.some((d) => d.attached) },
    { label: "Doctor confirmed", done: anyConfirmed && r.needs_doctor_confirmation.length === 0 },
    { label: "Ready for review", done: r.ready },
    { label: "Package drafted", done: Boolean(data.package_generated_at) },
    { label: "Coordinator approved", done: data.status === "approved_by_coordinator" },
  ];
  const current = steps.findIndex((s) => !s.done);
  return (
    <ol className="grid grid-cols-6 gap-1 rounded-2xl border border-line bg-panel px-3 py-3 shadow-[0_1px_2px_rgba(15,23,42,0.04)]" aria-label="Claim stages">
      {steps.map((s, i) => (
        <li key={s.label} className="relative flex flex-col items-center text-center">
          {i > 0 && <span className={cx("absolute right-1/2 top-3 h-0.5 w-full -translate-y-1/2", steps[i - 1].done && (s.done || i === current) ? "bg-teal-500" : "bg-slate-200")} />}
          <span
            className={cx(
              "relative z-10 flex h-6 w-6 items-center justify-center rounded-full text-[10px] font-semibold ring-4 ring-panel",
              s.done ? "bg-teal-500 text-white" : i === current ? "bg-panel text-teal-700 ring-teal-100 outline-2 outline-teal-500" : "bg-slate-100 text-slate-400",
            )}
          >
            {s.done ? <CheckIcon size={13} /> : i + 1}
          </span>
          <span className={cx("mt-1.5 text-[10.5px] leading-tight", s.done ? "font-medium text-slate-700" : i === current ? "font-semibold text-teal-700" : "text-slate-400")}>{s.label}</span>
        </li>
      ))}
    </ol>
  );
}

function InsurerPicker({ caseId, onCase }: { caseId: number; onCase: (c: CaseDetailT) => void }) {
  const [formats, setFormats] = useState<{ id: string; name: string }[]>([]);
  useEffect(() => {
    api.formats().then(setFormats).catch(() => setFormats([]));
  }, []);
  return (
    <label className="flex items-center gap-1.5 text-xs text-slate-500">
      Insurer:
      <select className="rounded border border-slate-300 bg-panel px-1.5 py-0.5 text-xs text-slate-700" defaultValue="" onChange={(e) => e.target.value && api.setInsurer(caseId, e.target.value).then(onCase)}>
        <option value="">Say it, or choose…</option>
        {formats.map((f) => (
          <option key={f.id} value={f.id}>{f.name}</option>
        ))}
      </select>
    </label>
  );
}
