import { useEffect, useState, type ReactNode } from "react";
import type { ProviderStatus } from "../lib/types";
import type { VoiceLang } from "../voice/engines";
import { CardIcon, StethoscopeIcon } from "./icons";

type Theme = "light" | "dark";
const THEME_KEY = "claimproof.theme";

function initialTheme(): Theme {
  try {
    const saved = localStorage.getItem(THEME_KEY);
    if (saved === "light" || saved === "dark") return saved;
  } catch {
    /* storage blocked: fall back to the system setting */
  }
  return window.matchMedia?.("(prefers-color-scheme: dark)").matches ? "dark" : "light";
}

/** Whole-app light or dark theme: follows the system until the user picks one, then remembers it. */
export function useTheme(): [Theme, () => void] {
  const [theme, setTheme] = useState<Theme>(initialTheme);
  useEffect(() => {
    document.documentElement.classList.toggle("dark", theme === "dark");
  }, [theme]);
  const toggle = () =>
    setTheme((t) => {
      const next = t === "dark" ? "light" : "dark";
      try {
        localStorage.setItem(THEME_KEY, next);
      } catch {
        /* not remembered, still applied */
      }
      return next;
    });
  return [theme, toggle];
}

function ThemeToggle() {
  const [theme, toggle] = useTheme();
  const dark = theme === "dark";
  return (
    <button onClick={toggle} aria-label={dark ? "Switch to light mode" : "Switch to dark mode"} title={dark ? "Light mode" : "Dark mode"} className="flex h-8 w-8 items-center justify-center rounded-lg text-slate-500 ring-1 ring-slate-200 transition-colors hover:bg-slate-100 hover:text-slate-800" data-testid="theme-toggle">
      {dark ? (
        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true"><circle cx="12" cy="12" r="4" /><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4" /></svg>
      ) : (
        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z" /></svg>
      )}
    </button>
  );
}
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
        <div className="text-[15px] font-semibold tracking-tight text-slate-900">ClaimProof</div>
        <div className="text-[11px] text-slate-500">{subtitle}</div>
      </div>
    </a>
  );
}

export function LanguageToggle({ value, onChange }: { value: VoiceLang; onChange: (v: VoiceLang) => void; dark?: boolean }) {
  const opts: { v: VoiceLang; label: string }[] = [
    { v: "en", label: "EN" },
    { v: "hi", label: "हिं" },
    { v: "auto", label: "Auto" },
  ];
  return (
    <div className={cx("inline-flex rounded-lg p-0.5 text-xs", "bg-slate-100")} role="radiogroup" aria-label="Voice language">
      {opts.map((o) => (
        <button
          key={o.v}
          role="radio"
          aria-checked={value === o.v}
          onClick={() => onChange(o.v)}
          className={cx(
            "rounded-md px-2.5 py-1 font-medium transition-colors",
            value === o.v ? "bg-panel text-slate-900 shadow-sm" : "text-slate-500 hover:text-slate-700",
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
    <div className="flex items-center gap-2 rounded-lg bg-slate-50 px-2.5 py-1 ring-1 ring-slate-200" title={`${label}: ${value}`}>
      <span className="relative flex h-2 w-2">
        {live && <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-emerald-400 opacity-60" />}
        <span className={cx("relative inline-flex h-2 w-2 rounded-full", live ? "bg-emerald-400" : "bg-slate-500")} />
      </span>
      <div className="leading-tight">
        <div className="text-[9.5px] uppercase tracking-wider text-slate-500">{label}</div>
        <div className="max-w-[180px] truncate text-[11.5px] font-medium text-slate-700">{value}</div>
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
    <header className="relative z-20 flex h-14 shrink-0 items-center gap-6 border-b border-line bg-panel px-5">
      <Logo />
      <nav className="flex items-center gap-1" aria-label="Screens">
        {nav.map((n) => (
          <a
            key={n.id}
            href={n.href}
            aria-current={active === n.id ? "page" : undefined}
            className={cx("inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-[13px] font-medium transition-colors", active === n.id ? "bg-slate-100 text-slate-900" : "text-slate-500 hover:bg-slate-50 hover:text-slate-800")}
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
        <ThemeToggle />
      </div>
    </header>
  );
}

export function DemoBanner({ status }: { status: ProviderStatus | null }) {
  if (!status?.demo_mode) return null;
  return (
    <div className="border-b border-amber-200 bg-amber-50 px-6 py-1.5 text-center text-xs text-amber-800">
      <strong className="text-amber-900">Demo mode</strong> · no API keys set: the built-in rule-based assistant and browser voice are answering. All patient data is synthetic; insurer formats are mock.
    </div>
  );
}
