import { formatDateTime } from "../lib/format";
import type { DoctorQuestionT } from "../lib/types";
import { StethoscopeIcon } from "./icons";
import { Card, EmptyState, cx } from "./ui";

const STATUS: Record<string, { label: string; cls: string }> = {
  pending: { label: "Waiting for doctor", cls: "bg-sky-50 text-sky-800" },
  answered_awaiting_confirmation: { label: "Answered — awaiting 'yes'", cls: "bg-amber-50 text-amber-800" },
  confirmed: { label: "Confirmed", cls: "bg-emerald-50 text-emerald-800" },
  skipped: { label: "Skipped — remind?", cls: "bg-rose-50 text-rose-700" },
};

export function DoctorQuestions({ questions }: { questions: DoctorQuestionT[] }) {
  return (
    <Card
      title="Doctor questions"
      actions={
        <a href="/doctor" target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-xs font-medium text-teal-700 hover:underline">
          <StethoscopeIcon size={14} /> Open Doctor Console
        </a>
      }
    >
      {questions.length === 0 ? (
        <EmptyState>No doctor questions yet. Say “Ask the doctor”.</EmptyState>
      ) : (
        <ul className="flex flex-col gap-3">
          {questions.map((q) => (
            <li key={q.id} className="rounded-lg border border-slate-200 p-3">
              <div className="flex items-center justify-between gap-2">
                <span className={cx("rounded-full px-2 py-0.5 text-[11px] font-medium", STATUS[q.status]?.cls)}>{STATUS[q.status]?.label ?? q.status}</span>
                <span className="text-[11px] text-slate-400">{q.purpose === "correction" ? "Correction · " : q.purpose === "tpa_query" ? "For TPA query · " : ""}{formatDateTime(q.asked_at)}</span>
              </div>
              <p className="mt-2 text-sm text-slate-700">{q.question_text}</p>
              {q.answer_transcript && <p className="mt-2 border-l-2 border-sky-300 pl-2 text-xs italic text-slate-600">🩺 “{q.answer_transcript}”</p>}
              {Object.keys(q.proposed_values).length > 0 && (
                <dl className="mt-2 grid grid-cols-[auto,1fr] gap-x-3 gap-y-1 text-xs">
                  {Object.entries(q.proposed_values).map(([k, v]) => (
                    <div key={k} className="contents">
                      <dt className="text-slate-500">{k.replaceAll("_", " ")}</dt>
                      <dd className="text-slate-800">{v}</dd>
                    </div>
                  ))}
                </dl>
              )}
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}
