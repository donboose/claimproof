import { useEffect, useRef } from "react";
import { formatTime } from "../lib/format";
import type { Turn } from "../lib/types";
import { TraceView } from "./TraceView";
import { EmptyState, cx } from "./ui";

export function ConversationPanel({ turns, interim, listening, traces = false }: { turns: Turn[]; interim: string; listening: boolean; traces?: boolean }) {
  const end = useRef<HTMLDivElement>(null);
  useEffect(() => {
    end.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [turns.length, interim]);
  return (
    <div className="flex flex-col gap-3">
      {turns.length === 0 && !interim && <EmptyState>Your conversation with ClaimProof appears here.</EmptyState>}
      {turns.map((t) => (
        <div key={t.id} className="flex flex-col gap-1.5">
          {t.speaker === "coordinator" && t.transcript && (
            <div className="ml-auto max-w-[85%] rounded-2xl rounded-br-md bg-teal-700 px-3.5 py-2 text-sm text-white">
              {t.transcript}
              <span className="ml-2 align-middle text-[10px] text-teal-100">{formatTime(t.created_at)}</span>
            </div>
          )}
          {t.speaker === "coordinator_action" && <div className="ml-auto rounded-full bg-slate-100 px-3 py-1 text-xs text-slate-600">{t.transcript}</div>}
          {t.reply && (
            <div className={cx("max-w-[90%] rounded-2xl rounded-bl-md px-3.5 py-2 text-sm leading-relaxed", t.speaker === "system" ? "border border-sky-200 bg-sky-50 text-sky-900" : "border border-slate-200 bg-white text-slate-800")}>
              {t.speaker === "system" && <span className="mb-0.5 block text-[10px] font-semibold uppercase tracking-wide text-sky-700">Update</span>}
              {t.reply}
              {traces && t.speaker !== "system" && <div className="mt-1"><TraceView turnId={t.id} /></div>}
            </div>
          )}
        </div>
      ))}
      {interim && (
        <div className={cx("ml-auto max-w-[85%] rounded-2xl rounded-br-md border border-dashed px-3.5 py-2 text-sm", listening ? "border-rose-300 bg-rose-50 text-rose-900" : "border-teal-300 bg-teal-50 text-teal-900")}>
          {interim}
          {listening && <span className="ml-1 inline-block h-3 w-1 animate-pulse bg-rose-500 align-middle" />}
        </div>
      )}
      <div ref={end} />
    </div>
  );
}
