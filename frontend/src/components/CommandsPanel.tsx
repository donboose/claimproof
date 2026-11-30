import { useCallback, useEffect, useState } from "react";
import { api } from "../lib/api";
import type { SavedCommandT } from "../lib/types";
import { useServerEvents } from "../lib/useEvents";
import { BoltIcon, XIcon } from "./icons";
import { cx } from "./ui";

/** The user's saved voice commands, as chips in the agent panel. Created, run, shared and deleted by voice; the controls are a convenience. */
export function CommandsPanel({ userId, example, onRun }: { userId: number | null; example: string; onRun?: (trigger: string) => void }) {
  const [cmds, setCmds] = useState<SavedCommandT[]>([]);
  const refresh = useCallback(() => {
    if (userId) api.commands(userId).then(setCmds).catch(() => undefined);
  }, [userId]);
  useEffect(refresh, [refresh]);
  useServerEvents((e) => {
    if (e.type === "conversation") refresh();
  });
  if (!userId) return null;
  return (
    <div data-testid="commands">
      <div className="mb-1.5 flex items-center gap-1.5 text-[10.5px] font-semibold uppercase tracking-[0.08em] text-slate-500">
        <BoltIcon size={11} className="text-amber-300" /> Saved commands
      </div>
      {cmds.length === 0 ? (
        <p className="text-[11.5px] text-slate-500">None yet. After any request, say “{example}”.</p>
      ) : (
        <ul className="flex flex-wrap gap-1.5">
          {cmds.map((c) => {
            const trig = c.triggers[0]?.replace("{bed}", "bed …") ?? c.name;
            return (
              <li key={c.id} className="group inline-flex items-center rounded-lg bg-amber-300/[0.07] ring-1 ring-inset ring-amber-300/20" title={`${c.description}${c.use_count ? ` · used ${c.use_count}×` : ""}`}>
                <button className="flex items-center gap-1 py-1 pl-2 pr-1.5 text-[11.5px] font-medium text-amber-100 hover:text-white" onClick={() => onRun && !trig.includes("…") && onRun(trig)}>
                  <BoltIcon size={11} className="text-amber-300" />“{trig}”
                  {c.shared && <span className="text-[10px] text-amber-300/70">shared</span>}
                </button>
                {c.user_id === userId && (
                  <>
                    <button className={cx("px-1 text-[10px]", c.shared ? "text-teal-300" : "text-slate-500 hover:text-slate-200")} onClick={() => api.patchCommand(c.id, userId, { shared: !c.shared }).then(refresh)} aria-pressed={c.shared} title={c.shared ? "Stop sharing" : "Share with the desk"}>
                      {c.shared ? "★" : "☆"}
                    </button>
                    <button className="pr-1.5 text-slate-500 hover:text-rose-300" onClick={() => api.patchCommand(c.id, userId, { enabled: false }).then(refresh)} aria-label={`Delete ${c.name}`}>
                      <XIcon size={11} />
                    </button>
                  </>
                )}
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}
