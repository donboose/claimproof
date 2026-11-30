import type { ProviderStatus } from "../lib/types";
import { AlertIcon } from "./icons";
import { cx } from "./ui";

export function ProviderBadges({ status }: { status: ProviderStatus | null }) {
  if (!status) return null;
  const badge = (label: string, live: boolean) => (
    <span key={label} className={cx("inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-xs font-medium ring-1 ring-inset", live ? "bg-teal-50 text-teal-800 ring-teal-200" : "bg-slate-50 text-slate-600 ring-slate-200")}>
      <span className={cx("h-1.5 w-1.5 rounded-full", live ? "bg-teal-500" : "bg-slate-400")} />
      {label}
    </span>
  );
  return (
    <div className="flex flex-wrap items-center gap-1.5">
      {badge(status.voice_label, status.stt.server_side)}
      {badge(status.llm.label, status.llm.key_set)}
    </div>
  );
}

export function DemoBanner({ status }: { status: ProviderStatus | null }) {
  if (!status?.demo_mode) return null;
  return (
    <div className="border-b border-amber-200 bg-amber-50 px-6 py-1.5 text-center text-xs text-amber-900">
      <strong>Demo mode</strong> — no API keys set, using the built-in rule-based assistant and browser voice. All patient data is synthetic. Mock insurer formats (demo).
    </div>
  );
}

export function VoiceSupportBanner({ reason }: { reason: string | null }) {
  if (!reason) return null;
  return (
    <div className="flex items-center gap-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-900" role="alert">
      <AlertIcon size={16} className="shrink-0" />
      {reason}
    </div>
  );
}
