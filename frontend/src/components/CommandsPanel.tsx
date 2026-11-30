import { useCallback, useEffect, useState } from "react";
import { api } from "../lib/api";
import type { SavedCommandT } from "../lib/types";
import { useServerEvents } from "../lib/useEvents";
import { cx } from "./ui";

/** The user's saved voice commands. Created, run, shared and deleted by voice; the toggles here are a convenience. */
export function CommandsPanel({ userId, example }: { userId: number | null; example: string }) {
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
    <div className="rounded-xl bg-white p-3 ring-1 ring-slate-200" data-testid="commands">
      <h2 className="text-xs font-semibold uppercase tracking-wide text-slate-500">Saved commands</h2>
      {cmds.length === 0 ? (
        <p className="mt-1 text-xs text-slate-500">None yet. After any request, say “{example}”.</p>
      ) : (
        <ul className="mt-1 flex flex-col divide-y divide-slate-100">
          {cmds.map((c) => (
            <li key={c.id} className="flex items-start gap-2 py-1.5 text-xs">
              <div className="min-w-0 flex-1">
                <div className="font-medium text-slate-800">“{c.triggers[0]?.replace("{bed}", "bed …") ?? c.name}”</div>
                <div className="text-slate-500">{c.description}{c.use_count ? ` · used ${c.use_count}×` : ""}</div>
              </div>
              {c.user_id === userId && (
                <>
                  <button className={cx("rounded px-1.5 py-0.5", c.shared ? "bg-teal-50 text-teal-800" : "text-slate-500 hover:text-teal-800")} onClick={() => api.patchCommand(c.id, userId, { shared: !c.shared }).then(refresh)} aria-pressed={c.shared}>
                    {c.shared ? "shared" : "share"}
                  </button>
                  <button className="rounded px-1.5 py-0.5 text-slate-400 hover:text-rose-700" onClick={() => api.patchCommand(c.id, userId, { enabled: false }).then(refresh)} aria-label={`Delete ${c.name}`}>
                    ✕
                  </button>
                </>
              )}
              {c.user_id !== userId && <span className="text-slate-400">shared</span>}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
