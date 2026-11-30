import { useRef, useState } from "react";
import { api } from "../lib/api";
import { formatDateTime } from "../lib/format";
import type { CaseDetailT } from "../lib/types";
import { CheckIcon, DocIcon, UploadIcon, XIcon } from "./icons";
import { useToast } from "./Toasts";
import { Button, Card, Spinner, cx } from "./ui";

const RECORD_FOR_DOC: Record<string, string> = { cbc_report: "cbc_report", usg_report: "usg_report", clinical_notes: "clinical_note", policy_card: "policy_card", id_proof: "id_proof" };
const TYPE_LABEL: Record<string, string> = { clinical_note: "Clinical note", investigation_report: "Investigation report", policy_card: "Policy card", id_proof: "ID proof", other: "Other" };

interface Props {
  data: CaseDetailT;
  onCase: (c: CaseDetailT) => void;
  onAgentText: (text: string, hi?: string) => void;
}

export function DocumentPanel({ data, onCase, onAgentText }: Props) {
  const [busy, setBusy] = useState(false);
  const [drag, setDrag] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  const toast = useToast();

  const run = async (fn: () => Promise<{ reply: string; reply_hi?: string; case: CaseDetailT } | CaseDetailT>) => {
    setBusy(true);
    try {
      const res = await fn();
      if ("case" in res) {
        onCase(res.case);
        onAgentText(res.reply, res.reply_hi);
      } else onCase(res);
    } catch (e) {
      toast(e instanceof Error ? e.message : "Upload failed", "warning");
    } finally {
      setBusy(false);
    }
  };

  const upload = (files: FileList | null) => files?.length && run(() => api.upload(data.id, Array.from(files)));

  return (
    <div className="flex flex-col gap-4">
      <Card
        title="Hospital records & documents"
        actions={
          <Button variant="primary" disabled={busy} onClick={() => run(() => api.loadSamples(data.id))} data-testid="load-samples">
            {busy ? <Spinner /> : <DocIcon size={16} />} Fetch hospital records
          </Button>
        }
      >
        <div
          onDragOver={(e) => { e.preventDefault(); setDrag(true); }}
          onDragLeave={() => setDrag(false)}
          onDrop={(e) => { e.preventDefault(); setDrag(false); upload(e.dataTransfer.files); }}
          onClick={() => input.current?.click()}
          className={cx("flex cursor-pointer flex-col items-center gap-1 rounded-lg border-2 border-dashed px-4 py-5 text-center text-sm transition-colors", drag ? "border-teal-500 bg-teal-50" : "border-slate-200 bg-slate-50/60 text-slate-500 hover:border-teal-300")}
        >
          <UploadIcon size={22} className="text-slate-400" />
          <span>Drop clinical notes or reports here (PDF or text), or click to choose</span>
          <span className="text-xs text-slate-400">Image-only scans: OCR unavailable in this build</span>
          <input ref={input} type="file" multiple accept=".pdf,.txt,.md,image/*" className="hidden" onChange={(e) => upload(e.target.files)} />
        </div>
        {data.documents.length > 0 && (
          <ul className="mt-3 divide-y divide-slate-100">
            {data.documents.map((d) => (
              <li key={d.id} className="flex items-center gap-2 py-2 text-sm">
                <DocIcon size={16} className="text-slate-400" />
                <a href={`/api/documents/${d.id}`} target="_blank" rel="noreferrer" className="truncate text-teal-800 hover:underline">{d.filename}</a>
                <span className="rounded bg-slate-100 px-1.5 text-[11px] text-slate-600">{TYPE_LABEL[d.doc_type] ?? d.doc_type}</span>
                {d.note && <span className="text-[11px] text-amber-700">{d.note}</span>}
                <span className="ml-auto text-[11px] text-slate-400">{formatDateTime(d.uploaded_at)}</span>
              </li>
            ))}
          </ul>
        )}
      </Card>
      <Card title={`Supporting-document checklist${data.format ? ` — ${data.format.name}` : ""}`}>
        {!data.format && <p className="text-sm text-slate-500">Set the insurer to see its required documents.</p>}
        <ul className="divide-y divide-slate-100">
          {data.readiness.documents.map((d) => (
            <li key={d.id} className="flex items-center gap-2 py-2 text-sm" data-testid={`doc-${d.id}`}>
              {d.attached ? <CheckIcon size={16} className="text-emerald-600" /> : <XIcon size={16} className={d.mandatory ? "text-rose-600" : "text-slate-400"} />}
              <span className={cx(d.attached ? "text-slate-800" : "text-slate-600")}>{d.label}</span>
              {!d.mandatory && <span className="text-[11px] text-slate-400">optional</span>}
              <span className="ml-auto flex items-center gap-1.5">
                {d.attached ? (
                  <span className="text-[11px] text-slate-500">{d.how}</span>
                ) : (
                  <>
                    {RECORD_FOR_DOC[d.id] && (
                      <Button variant="ghost" className="!px-2 !py-0.5 text-xs" disabled={busy} onClick={() => run(() => api.loadSamples(data.id, [RECORD_FOR_DOC[d.id]]))}>Fetch from HIS</Button>
                    )}
                    <Button variant="ghost" className="!px-2 !py-0.5 text-xs" disabled={busy} onClick={() => run(() => api.markAttached(data.id, d.id))}>Mark attached</Button>
                  </>
                )}
              </span>
            </li>
          ))}
        </ul>
      </Card>
    </div>
  );
}
