import { useEffect, useState } from "react";
import { api } from "../lib/api";
import { formatDateTime } from "../lib/format";
import type { CaseDetailT } from "../lib/types";
import { DownloadIcon } from "./icons";
import { useToast } from "./Toasts";
import { Button, Card, EmptyState, Spinner, cx } from "./ui";

const STATUS: Record<string, { label: string; cls: string }> = {
  open: { label: "Open — documents needed", cls: "bg-rose-50 text-rose-700" },
  awaiting_doctor: { label: "Waiting for doctor", cls: "bg-sky-50 text-sky-800" },
  response_ready: { label: "Response draft ready", cls: "bg-emerald-50 text-emerald-800" },
};

export function TPAPanel({ data, onCase, onAgentText }: { data: CaseDetailT; onCase: (c: CaseDetailT) => void; onAgentText: (t: string, hi?: string) => void }) {
  const [canned, setCanned] = useState<{ id: string; text: string }[]>([]);
  const [busy, setBusy] = useState<string | null>(null);
  const toast = useToast();
  useEffect(() => {
    api.cannedTpa().then(setCanned).catch(() => undefined);
  }, []);

  const simulate = async (id: string, text: string) => {
    setBusy(id);
    try {
      const res = await api.simulateTpa(data.id, text);
      onCase(res.case);
      onAgentText(res.reply, res.reply_hi);
    } catch (e) {
      toast(e instanceof Error ? e.message : "Could not register the query", "warning");
    } finally {
      setBusy(null);
    }
  };

  return (
    <div className="flex flex-col gap-4">
      <Card title="Simulate a TPA query">
        <p className="mb-2 text-xs text-slate-500">Or say it: “The TPA is asking for additional clinical justification for surgery.” Simulated queries only — no live TPA integration.</p>
        <div className="flex flex-col gap-2">
          {canned.map((q) => (
            <Button key={q.id} className="!justify-start text-left" disabled={busy !== null} onClick={() => simulate(q.id, q.text)}>
              {busy === q.id && <Spinner />} {q.text}
            </Button>
          ))}
        </div>
      </Card>
      <Card title="TPA queries">
        {data.tpa_queries.length === 0 ? (
          <EmptyState>No TPA queries for this case.</EmptyState>
        ) : (
          <ul className="flex flex-col gap-3">
            {data.tpa_queries.map((q) => (
              <li key={q.id} className="rounded-lg border border-slate-200 p-3">
                <div className="flex items-center justify-between gap-2">
                  <span className={cx("rounded-full px-2 py-0.5 text-[11px] font-medium", STATUS[q.status]?.cls)}>{STATUS[q.status]?.label ?? q.status}</span>
                  <span className="text-[11px] text-slate-400">{formatDateTime(q.created_at)}</span>
                </div>
                <p className="mt-2 text-sm font-medium text-slate-800">“{q.query_text}”</p>
                {q.response_draft && (
                  <>
                    <pre className="mt-2 max-h-72 overflow-auto whitespace-pre-wrap rounded-md bg-slate-50 p-3 font-sans text-xs leading-relaxed text-slate-700">{q.response_draft}</pre>
                    <a href={`/api/tpa-queries/${q.id}/letter`} target="_blank" rel="noreferrer" className="mt-2 inline-flex items-center gap-1 text-xs font-medium text-teal-700 hover:underline">
                      <DownloadIcon size={14} /> Response letter (PDF draft)
                    </a>
                  </>
                )}
              </li>
            ))}
          </ul>
        )}
      </Card>
    </div>
  );
}
