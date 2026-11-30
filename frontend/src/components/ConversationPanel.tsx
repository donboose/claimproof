import { useEffect, useRef } from "react";
import { formatTime } from "../lib/format";
import type { AgentTraceT, Turn } from "../lib/types";
import { BoltIcon, LockIcon, ShieldIcon, SparkIcon, ToolIcon } from "./icons";
import { EmptyState, cx } from "./ui";

const OUTCOME: Record<string, { label: string; icon: React.ReactNode; cls: string }> = {
  deterministic: { label: "Your yes/no · decided in code", icon: <LockIcon size={11} />, cls: "text-emerald-300 bg-emerald-400/10 ring-emerald-400/20" },
  command: { label: "Saved command · no model", icon: <BoltIcon size={11} />, cls: "text-amber-200 bg-amber-400/10 ring-amber-400/20" },
  fallback: { label: "Basic mode · model unreachable", icon: <ShieldIcon size={11} />, cls: "text-slate-300 bg-white/5 ring-white/10" },
  deadline: { label: "Time limit reached", icon: <ShieldIcon size={11} />, cls: "text-rose-300 bg-rose-400/10 ring-rose-400/20" },
  error: { label: "Model error", icon: <ShieldIcon size={11} />, cls: "text-rose-300 bg-rose-400/10 ring-rose-400/20" },
};

/** The agent's work for one turn: each tool call, what waited for a yes, what the guardrails refused. */
export function ToolTrail({ trace }: { trace: AgentTraceT | undefined }) {
  if (!trace) return null;
  const o = OUTCOME[trace.outcome];
  if (!trace.tool_calls.length && !o) return null;
  return (
    <div className="mt-2 flex flex-wrap items-center gap-1">
      {o && <span className={cx("inline-flex items-center gap-1 rounded-md px-1.5 py-0.5 text-[10.5px] font-medium ring-1 ring-inset", o.cls)}>{o.icon}{o.label}</span>}
      {trace.tool_calls.map((c, i) => {
        const waiting = c.status === "confirmation_required";
        const refused = !c.ok && !waiting && !!c.error;
        return (
          <span
            key={i}
            title={refused ? `Refused: ${c.error}` : waiting ? "Waiting for the user's yes" : `${c.ms} ms`}
            className={cx(
              "inline-flex items-center gap-1 rounded-md px-1.5 py-0.5 font-mono text-[10.5px] ring-1 ring-inset",
              waiting ? "bg-amber-400/10 text-amber-200 ring-amber-400/25" : refused ? "bg-rose-500/10 text-rose-300 ring-rose-400/25" : "bg-teal-400/[0.08] text-teal-200 ring-teal-400/20",
            )}
          >
            {waiting ? <LockIcon size={10} /> : refused ? <ShieldIcon size={10} /> : <ToolIcon size={10} />}
            {c.tool}
            {c.confirmed && <span className="text-emerald-300">· after yes</span>}
            {waiting && <span>· awaiting yes</span>}
            {refused && <span>· blocked</span>}
          </span>
        );
      })}
      <span className="ml-0.5 font-mono text-[10px] text-slate-500">
        {(trace.latency_ms / 1000).toFixed(1)}s{trace.tokens_in ? ` · ${((trace.tokens_in + trace.tokens_out) / 1000).toFixed(1)}k tok` : ""}
      </span>
    </div>
  );
}

export function AgentBubble({ children, trace, time, kind = "agent" }: { children: React.ReactNode; trace?: AgentTraceT; time?: string; kind?: "agent" | "update" }) {
  return (
    <div className="flex max-w-[94%] animate-rise gap-2.5">
      <span className={cx("mt-0.5 flex h-6 w-6 shrink-0 items-center justify-center rounded-full", kind === "update" ? "bg-sky-400/15 text-sky-300" : "bg-gradient-to-br from-teal-400 to-indigo-500 text-white")}>
        <SparkIcon size={13} />
      </span>
      <div className="min-w-0">
        <div className={cx("rounded-2xl rounded-tl-md px-3.5 py-2.5 text-[13.5px] leading-relaxed ring-1 ring-inset", kind === "update" ? "bg-sky-400/[0.07] text-sky-100 ring-sky-400/20" : "bg-white/[0.045] text-slate-100 ring-white/10")}>
          {kind === "update" && <span className="mb-0.5 block text-[10px] font-semibold uppercase tracking-wider text-sky-300">Update</span>}
          {children}
        </div>
        <ToolTrail trace={trace} />
        {time && !trace && <div className="mt-1 text-[10px] text-slate-500">{time}</div>}
      </div>
    </div>
  );
}

export function UserBubble({ children, time, who }: { children: React.ReactNode; time?: string; who?: string }) {
  return (
    <div className="ml-auto max-w-[85%] animate-rise">
      <div className="rounded-2xl rounded-br-md bg-gradient-to-br from-teal-500 to-cyan-600 px-3.5 py-2 text-[13.5px] text-white shadow-lg shadow-teal-950/40">{children}</div>
      {(time || who) && <div className="mt-1 text-right text-[10px] text-slate-500">{[who, time].filter(Boolean).join(" · ")}</div>}
    </div>
  );
}

export function ConversationPanel({ turns, interim, listening, traces = {} }: { turns: Turn[]; interim: string; listening: boolean; traces?: Record<number, AgentTraceT> }) {
  const end = useRef<HTMLDivElement>(null);
  useEffect(() => {
    end.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [turns.length, interim, Object.keys(traces).length]);
  return (
    <div className="flex flex-col gap-3.5">
      {turns.length === 0 && !interim && <EmptyState dark>Your conversation with the copilot appears here.</EmptyState>}
      {turns.map((t) => (
        <div key={t.id} className="flex flex-col gap-2">
          {t.speaker === "coordinator" && t.transcript && <UserBubble time={formatTime(t.created_at)}>{t.transcript}</UserBubble>}
          {t.speaker === "coordinator_action" && <div className="mx-auto rounded-full bg-white/5 px-3 py-1 text-[11px] text-slate-400 ring-1 ring-white/10">{t.transcript}</div>}
          {t.reply && (
            <AgentBubble trace={traces[t.id]} time={formatTime(t.created_at)} kind={t.speaker === "system" ? "update" : "agent"}>
              {t.reply}
            </AgentBubble>
          )}
        </div>
      ))}
      {interim && (
        <div className={cx("ml-auto max-w-[85%] rounded-2xl rounded-br-md border border-dashed px-3.5 py-2 text-[13.5px]", listening ? "border-rose-400/50 bg-rose-500/10 text-rose-100" : "border-teal-400/40 bg-teal-400/10 text-teal-100")}>
          {interim}
          {listening && <span className="ml-1 inline-block h-3 w-1 animate-pulse bg-rose-400 align-middle" />}
        </div>
      )}
      <div ref={end} />
    </div>
  );
}
