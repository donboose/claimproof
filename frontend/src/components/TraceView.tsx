import { useState } from "react";
import { api } from "../lib/api";
import type { AgentTraceT } from "../lib/types";
import { cx } from "./ui";

const OUTCOME: Record<string, string> = {
  ok: "model",
  deterministic: "your yes/no, decided in code",
  command: "saved command, no model",
  fallback: "basic mode (model unreachable)",
  deadline: "time limit reached",
  error: "model error",
};

/** "What did it do?" for one agent turn: the tools it called, what the guardrails refused, and how long it took. */
export function TraceView({ turnId }: { turnId: number }) {
  const [trace, setTrace] = useState<AgentTraceT | null | undefined>(undefined);
  const [open, setOpen] = useState(false);
  const toggle = async () => {
    setOpen((o) => !o);
    if (trace === undefined) setTrace((await api.traces(turnId).catch(() => []))[0] ?? null);
  };
  return (
    <div className="text-[11px] text-slate-500">
      <button onClick={() => void toggle()} className="hover:text-teal-800" aria-expanded={open}>
        {open ? "Hide steps" : "What did it do?"}
      </button>
      {open && trace === null && <p className="mt-1">No trace for this turn.</p>}
      {open && trace && (
        <div className="mt-1 rounded-lg bg-slate-50 px-2.5 py-2 ring-1 ring-slate-200">
          <p>
            {OUTCOME[trace.outcome] ?? trace.outcome} · {(trace.latency_ms / 1000).toFixed(1)} s{trace.tokens_in ? ` · ${trace.tokens_in + trace.tokens_out} tokens` : ""}
          </p>
          {trace.tool_calls.length === 0 && <p>No tools called.</p>}
          <ol className="mt-1 flex flex-col gap-0.5">
            {trace.tool_calls.map((c, i) => (
              <li key={i} className="flex gap-1.5">
                <span className={cx("font-mono", c.ok ? "text-emerald-700" : c.status === "confirmation_required" ? "text-amber-700" : "text-rose-700")}>{c.tool.replaceAll("_", " ")}</span>
                <span className="truncate">
                  {Object.entries(c.args).filter(([, v]) => typeof v !== "object").map(([k, v]) => `${k}=${String(v)}`).join(" ")}
                  {c.confirmed ? " · after your yes" : ""}
                  {c.status === "confirmation_required" ? " · waiting for your yes" : ""}
                  {c.error ? ` · refused: ${c.error}` : ""}
                </span>
              </li>
            ))}
          </ol>
        </div>
      )}
    </div>
  );
}
