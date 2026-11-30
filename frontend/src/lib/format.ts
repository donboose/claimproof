const IST: Intl.DateTimeFormatOptions = { timeZone: "Asia/Kolkata" };

export function formatDate(iso: string | null | undefined): string {
  if (!iso) return "";
  return new Date(iso).toLocaleDateString("en-IN", { ...IST, day: "2-digit", month: "2-digit", year: "numeric" });
}

export function formatDateTime(iso: string | null | undefined): string {
  if (!iso) return "";
  const d = new Date(iso);
  return `${formatDate(iso)} ${d.toLocaleTimeString("en-IN", { ...IST, hour: "2-digit", minute: "2-digit", hour12: false })}`;
}

export function formatTime(iso: string | null | undefined): string {
  if (!iso) return "";
  return new Date(iso).toLocaleTimeString("en-IN", { ...IST, hour: "2-digit", minute: "2-digit", hour12: false });
}

export function formatINR(value: string | number): string {
  const n = typeof value === "number" ? value : Number(String(value).replace(/[^\d.]/g, ""));
  if (!Number.isFinite(n)) return String(value);
  return new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", maximumFractionDigits: 0 }).format(n);
}

export function displayValue(key: string, value: string | null): string {
  if (!value) return "";
  if (key === "estimated_cost_total") return formatINR(value);
  if (key === "expected_length_of_stay_days" && /^\d+$/.test(value)) return `${value} day${value === "1" ? "" : "s"}`;
  return value;
}

export const STATUS_LABELS: Record<string, string> = {
  draft: "Draft",
  collecting: "Collecting",
  ready_for_review: "Ready for review",
  approved_by_coordinator: "Coordinator approved",
  query_raised: "TPA query raised",
  query_response_ready: "Query response ready",
};
