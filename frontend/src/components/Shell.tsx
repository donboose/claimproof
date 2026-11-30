import type { ReactNode } from "react";
import type { ProviderStatus } from "../lib/types";
import type { VoiceLang } from "../voice/engines";
import { CardIcon, StethoscopeIcon } from "./icons";
import { cx } from "./ui";

export function Logo({ subtitle = "Cashless pre-auth copilot" }: { subtitle?: string }) {
  return (
    <a href="/" className="flex items-center gap-2.5">
      <svg width="30" height="30" viewBox="0 0 32 32" aria-hidden="true">
        <defs>
          <linearGradient id="lg" x1="0" y1="0" x2="1" y2="1">
            <stop offset="0" stopColor="#2dd4bf" />
            <stop offset="1" stopColor="#7c5cff" />
          </linearGradient>
        </defs>
        <rect width="32" height="32" rx="9" fill="url(#lg)" />
        <path d="M16 7.5l7 2.6v5.3c0 4.2-3 7.9-7 9.1-4-1.2-7-4.9-7-9.1v-5.3z" fill="rgba(255,255,255,0.16)" stroke="#fff" strokeWidth="1.6" />
        <path d="M12.6 15.8l2.4 2.4 4.4-4.6" stroke="#fff" strokeWidth="2.2" fill="none" strokeLinecap="round" strokeLinejoin="round" />
      </svg>
      <div className="leading-tight">
        <div className="text-[15px] font-semibold tracking-tight text-white">ClaimProof</div>
        <div className="text-[11px] text-slate-400">{subtitle}</div>
      </div>
    </a>
  );
}

export function LanguageToggle({ value, onChange, dark = true }: { value: VoiceLang; onChange: (v: VoiceLang) => void; dark?: boolean }) {
  const opts: { v: VoiceLang; label: string }[] = [
    { v: "en", label: "EN" },
    { v: "hi", label: "हिं" },
    { v: "auto", label: "Auto" },
  ];
  return (
    <div className={cx("inline-flex rounded-lg p-0.5 text-xs", dark ? "bg-white/5 ring-1 ring-white/10" : "bg-slate-100")} role="radiogroup" aria-label="Voice language">
      {opts.map((o) => (
        <button
          key={o.v}
          role="radio"
          aria-checked={value === o.v}
          onClick={() => onChange(o.v)}
          className={cx(
            "rounded-md px-2.5 py-1 font-medium transition-colors",
            dark ? (value === o.v ? "bg-white/15 text-white" : "text-slate-400 hover:text-slate-200") : value === o.v ? "bg-white text-slate-900 shadow-sm" : "text-slate-500 hover:text-slate-700",
          )}
        >
          {o.label}
        </button>
      ))}
    </div>
  );
}

function SystemDot({ label, value, live }: { label: string; value: string; live: boolean }) {
  return (
    <div className="flex items-center gap-2 rounded-lg bg-white/[0.04] px-2.5 py-1 ring-1 ring-white/10" title={`${label}: ${value}`}>
      <span className="relative flex h-2 w-2">
        {live && <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-emerald-400 opacity-60" />}
        <span className={cx("relative inline-flex h-2 w-2 rounded-full", live ? "bg-emerald-400" : "bg-slate-500")} />
      </span>
      <div className="leading-tight">
        <div className="text-[9.5px] uppercase tracking-wider text-slate-500">{label}</div>
        <div className="max-w-[180px] truncate text-[11.5px] font-medium text-slate-200">{value}</div>
      </div>
    </div>
  );
}

export function TopBar({ active, status, children }: { active: "desk" | "doctor"; status: ProviderStatus | null; children?: ReactNode }) {
  const nav = [
    { id: "desk", href: "/", label: "Insurance desk", icon: <CardIcon size={15} /> },
    { id: "doctor", href: "/doctor", label: "Doctor console", icon: <StethoscopeIcon size={15} /> },
  ];
  const model = status?.llm.key_set ? status.llm.model.split("/").pop() ?? status.llm.label : "Rule-based (demo)";
  return (
    <header className="relative z-20 flex h-14 shrink-0 items-center gap-6 border-b border-white/10 bg-ink-950 px-5">
      <Logo />
      <nav className="flex items-center gap-1" aria-label="Screens">
        {nav.map((n) => (
          <a
            key={n.id}
            href={n.href}
            aria-current={active === n.id ? "page" : undefined}
            className={cx("inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-[13px] font-medium transition-colors", active === n.id ? "bg-white/10 text-white" : "text-slate-400 hover:bg-white/5 hover:text-slate-200")}
          >
            {n.icon}
            {n.label}
          </a>
        ))}
      </nav>
      <div className="ml-auto flex items-center gap-2">
        {status && (
          <>
            <SystemDot label="Agent model" value={model} live={status.llm.key_set} />
            <SystemDot label="Voice" value={status.stt.server_side ? status.stt.label : "Browser speech"} live={status.stt.server_side} />
          </>
        )}
        {children}
      </div>
    </header>
  );
}

export function DemoBanner({ status }: { status: ProviderStatus | null }) {
  if (!status?.demo_mode) return null;
  return (
    <div className="border-b border-white/10 bg-ink-900 px-6 py-1.5 text-center text-xs text-amber-200/90">
      <strong className="text-amber-100">Demo mode</strong> · no API keys set: the built-in rule-based assistant and browser voice are answering. All patient data is synthetic; insurer formats are mock.
    </div>
  );
}
