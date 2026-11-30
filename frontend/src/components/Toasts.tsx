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
          <div key={t.id} className={cx("pointer-events-auto rounded-lg border px-4 py-3 text-sm shadow-lg", t.kind === "success" && "border-emerald-200 bg-emerald-50 text-emerald-900", t.kind === "warning" && "border-amber-200 bg-amber-50 text-amber-900", t.kind === "info" && "border-slate-200 bg-white text-slate-800")}>
            {t.message}
          </div>
        ))}
      </div>
    </ToastCtx.Provider>
  );
}

export const useToast = () => useContext(ToastCtx);
