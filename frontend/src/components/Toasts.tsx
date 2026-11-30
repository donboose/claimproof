import { createContext, useCallback, useContext, useState, type ReactNode } from "react";
import { cx } from "./ui";

type Kind = "info" | "success" | "warning";
interface Toast { id: number; message: string; kind: Kind }

const ToastCtx = createContext<(message: string, kind?: Kind) => void>(() => undefined);

export function ToastProvider({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<Toast[]>([]);
  const push = useCallback((message: string, kind: Kind = "info") => {
    const id = Date.now() + Math.random();
    setToasts((t) => [...t.slice(-3), { id, message, kind }]);
    window.setTimeout(() => setToasts((t) => t.filter((x) => x.id !== id)), kind === "warning" ? 7000 : 5000);
  }, []);
  return (
    <ToastCtx.Provider value={push}>
      {children}
      <div className="pointer-events-none fixed bottom-5 right-5 z-50 flex w-96 flex-col gap-2" role="status" aria-live="polite">
        {toasts.map((t) => (
          <div key={t.id} className="pointer-events-auto flex animate-rise items-start gap-2.5 rounded-xl border border-ink-700 bg-ink-900/95 px-4 py-3 text-sm text-slate-100 shadow-2xl backdrop-blur">
            <span className={cx("mt-1.5 h-2 w-2 shrink-0 rounded-full", t.kind === "success" ? "bg-emerald-400" : t.kind === "warning" ? "bg-amber-400" : "bg-sky-400")} />
            {t.message}
          </div>
        ))}
      </div>
    </ToastCtx.Provider>
  );
}

export const useToast = () => useContext(ToastCtx);
