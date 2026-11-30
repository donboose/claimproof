import type { ReactNode } from "react";
import { Button } from "./ui";

export function ConfirmModal({ title, children, confirmLabel, onConfirm, onCancel, busy }: { title: string; children: ReactNode; confirmLabel: string; onConfirm: () => void; onCancel: () => void; busy?: boolean }) {
  return (
    <div className="fixed inset-0 z-40 flex items-center justify-center bg-slate-950/40 dark:bg-black/60 p-4 backdrop-blur-sm" role="dialog" aria-modal="true" aria-label={title}>
      <div className="w-full max-w-md animate-rise rounded-2xl bg-panel p-5 shadow-2xl ring-1 ring-slate-200">
        <h2 className="text-base font-semibold text-slate-900">{title}</h2>
        <div className="mt-2 text-sm text-slate-600">{children}</div>
        <div className="mt-5 flex justify-end gap-2">
          <Button onClick={onCancel}>Cancel</Button>
          <Button variant="primary" onClick={onConfirm} disabled={busy} autoFocus>{confirmLabel}</Button>
        </div>
      </div>
    </div>
  );
}
