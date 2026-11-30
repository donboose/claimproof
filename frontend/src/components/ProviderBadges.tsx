import { AlertIcon } from "./icons";
export { DemoBanner } from "./Shell";

export function VoiceSupportBanner({ reason, dark }: { reason: string | null; dark?: boolean }) {
  if (!reason) return null;
  return (
    <div className={dark ? "flex items-center gap-2 rounded-lg border border-amber-400/30 bg-amber-400/10 px-3 py-2 text-xs text-amber-200" : "flex items-center gap-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-900"} role="alert">
      <AlertIcon size={15} className="shrink-0" />
      {reason}
    </div>
  );
}
