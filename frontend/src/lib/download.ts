/** Save a file the assistant pointed to (same-origin URL), as if the user had clicked a download link. */
export function startDownload(url: string, filename: string): void {
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.rel = "noopener";
  document.body.appendChild(a);
  a.click();
  a.remove();
}

export function downloadFrom(data: Record<string, unknown> | undefined): string | null {
  const d = data?.download as { url?: unknown; filename?: unknown } | undefined;
  if (!d || typeof d.url !== "string" || !d.url.startsWith("/api/") || typeof d.filename !== "string") return null;
  startDownload(d.url, d.filename);
  return d.filename;
}
