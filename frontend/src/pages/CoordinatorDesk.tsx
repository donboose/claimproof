import { useCallback, useEffect, useRef, useState } from "react";
import { CaseList } from "../components/CaseList";
import { CommandsPanel } from "../components/CommandsPanel";
import { ConversationPanel } from "../components/ConversationPanel";
import { SendIcon, StethoscopeIcon } from "../components/icons";
import { DemoBanner, ProviderBadges, VoiceSupportBanner } from "../components/ProviderBadges";
import { useToast } from "../components/Toasts";
import { Button, EmptyState, cx } from "../components/ui";
import { VoiceButton } from "../components/VoiceButton";
import { api } from "../lib/api";
import type { AdmittedPatient, CaseDetailT, CaseSummary, ProviderStatus, ServerEvent, Turn } from "../lib/types";
import { useServerEvents } from "../lib/useEvents";
import type { VoiceLang } from "../voice/engines";
import { useVoice } from "../voice/useVoice";
import { CaseDetail } from "./CaseDetail";

const EXAMPLES = [
  "Create a cashless case for bed 204",
  "The one with the cancer",
  "Fetch the records",
  "Is the case ready for pre-authorization?",
  "Which cases are still pending?",
];

export function Logo() {
  return (
    <div className="flex items-center gap-2">
      <svg width="28" height="28" viewBox="0 0 32 32" aria-hidden="true"><rect width="32" height="32" rx="8" fill="#0f766e" /><path d="M9 16.5l4.5 4.5L23 11" stroke="#fff" strokeWidth="3.2" fill="none" strokeLinecap="round" strokeLinejoin="round" /></svg>
      <div className="leading-tight">
        <div className="text-[15px] font-semibold text-slate-900">ClaimProof</div>
        <div className="text-[11px] text-slate-500">Voice-first insurance desk</div>
      </div>
    </div>
  );
}

export function LanguageToggle({ value, onChange }: { value: VoiceLang; onChange: (v: VoiceLang) => void }) {
  const opts: { v: VoiceLang; label: string }[] = [
    { v: "en", label: "English" },
    { v: "hi", label: "हिन्दी" },
    { v: "auto", label: "Auto" },
  ];
  return (
    <div className="inline-flex rounded-lg bg-slate-100 p-0.5 text-xs" role="radiogroup" aria-label="Voice language">
      {opts.map((o) => (
        <button key={o.v} role="radio" aria-checked={value === o.v} onClick={() => onChange(o.v)} className={cx("rounded-md px-2.5 py-1 font-medium", value === o.v ? "bg-white text-slate-900 shadow-sm" : "text-slate-500 hover:text-slate-700")}>
          {o.label}
        </button>
      ))}
    </div>
  );
}

export function CoordinatorDesk() {
  const toast = useToast();
  const [status, setStatus] = useState<ProviderStatus | null>(null);
  const [cases, setCases] = useState<CaseSummary[]>([]);
  const [selected, setSelected] = useState<number | null>(() => {
    const m = window.location.pathname.match(/^\/cases\/(\d+)/);
    return m ? Number(m[1]) : null;
  });
  const [detail, setDetail] = useState<CaseDetailT | null>(null);
  const [turns, setTurns] = useState<Turn[]>([]);
  const [lang, setLang] = useState<VoiceLang>("auto");
  const [typed, setTyped] = useState("");
  const [agentV2, setAgentV2] = useState(false);
  const [deskUser, setDeskUser] = useState<number | null>(null);
  const [lastReply, setLastReply] = useState<string>("Hello! Tap the mic and tell me what you need — for example, “Create a cashless case for bed 204.”");
  const [sending, setSending] = useState(false);
  const selectedRef = useRef(selected);
  selectedRef.current = selected;
  const viaVoice = useRef(false);

  const [patients, setPatients] = useState<AdmittedPatient[]>([]);
  const refreshCases = useCallback(() => {
    api.cases().then(setCases).catch(() => undefined);
    api.patients().then(setPatients).catch(() => undefined);
  }, []);
  const refreshDetail = useCallback((id: number | null) => {
    if (!id) return setDetail(null);
    api.caseDetail(id).then(setDetail).catch(() => setDetail(null));
  }, []);
  const refreshTurns = useCallback((id: number | null) => api.conversation(id).then(setTurns).catch(() => undefined), []);

  useEffect(() => {
    api.status().then(setStatus).catch(() => toast("Can't reach the ClaimProof server.", "warning"));
    api.agentInfo().then((i) => setAgentV2(i.version === "v2")).catch(() => undefined);
    api.users("coordinator").then((u) => setDeskUser(u[0]?.id ?? null)).catch(() => undefined);
    refreshCases();
  }, [refreshCases, toast]);

  useEffect(() => {
    refreshDetail(selected);
    refreshTurns(selected);
    const path = selected ? `/cases/${selected}` : "/";
    if (window.location.pathname !== path) window.history.replaceState(null, "", path);
  }, [selected, refreshDetail, refreshTurns]);

  const refreshTimer = useRef<number | null>(null);
  useServerEvents((e: ServerEvent) => {
    if (e.type === "notification" && e.message) toast(e.message, e.kind === "success" ? "success" : e.kind === "warning" ? "warning" : "info");
    if (refreshTimer.current) window.clearTimeout(refreshTimer.current);
    refreshTimer.current = window.setTimeout(() => {
      refreshCases();
      const cur = selectedRef.current;
      if (cur && (!e.case_id || e.case_id === cur)) {
        refreshDetail(cur);
        refreshTurns(cur);
      }
    }, 250);
  });

  const voice = useVoice({
    serverStt: Boolean(status?.stt.server_side),
    serverTts: Boolean(status?.tts.server_side),
    lang,
    onFinal: (text) => {
      viaVoice.current = true;
      void send(text);
    },
    onToast: toast,
  });

  const speakAndShow = useCallback(
    async (text: string, bcp47: string, listenAfter = false) => {
      setLastReply(text);
      const result = await voice.speak(text, bcp47);
      if (listenAfter && result === "spoken" && viaVoice.current && voice.support.stt) voice.startListening();
    },
    [voice],
  );

  const send = async (text: string) => {
    const t = text.trim();
    if (!t) return;
    setSending(true);
    try {
      const res = await api.message(t, selectedRef.current, lang);
      voice.setInterim("");
      voice.markIdle();
      if (res.case_id && res.case_id !== selectedRef.current) setSelected(res.case_id);
      else {
        refreshDetail(res.case_id);
        refreshTurns(res.case_id);
      }
      refreshCases();
      void speakAndShow(res.reply, res.language, res.awaiting_confirmation);
    } catch (e) {
      voice.markIdle();
      voice.setInterim("");
      toast(e instanceof Error ? e.message : "Something went wrong", "warning");
    } finally {
      setSending(false);
    }
  };

  const onAgentText = (en: string, hi?: string) => {
    const useHi = lang === "hi" && hi;
    refreshTurns(selectedRef.current);
    refreshCases();
    void speakAndShow(useHi ? hi : en, useHi ? "hi-IN" : "en-IN");
  };

  const submitTyped = (e: React.FormEvent) => {
    e.preventDefault();
    viaVoice.current = false;
    const t = typed;
    setTyped("");
    void send(t);
  };

  return (
    <div className="flex h-screen flex-col bg-slate-50 text-slate-800">
      <DemoBanner status={status} />
      <header className="flex items-center justify-between border-b border-slate-200 bg-white px-5 py-2.5">
        <Logo />
        <div className="flex items-center gap-3">
          <ProviderBadges status={status} />
          <a href="/doctor" target="_blank" rel="noreferrer" className="inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-sm font-medium text-teal-700 hover:bg-teal-50">
            <StethoscopeIcon size={16} /> Doctor Console
          </a>
        </div>
      </header>
      <div className="grid min-h-0 flex-1 grid-cols-[260px_minmax(420px,1fr)_minmax(560px,1.3fr)]">
        <aside className="flex min-h-0 flex-col border-r border-slate-200 bg-white">
          <div className="flex items-center justify-between px-4 pb-2 pt-3">
            <h2 className="text-xs font-semibold uppercase tracking-wide text-slate-500">Cases</h2>
            <span className="text-xs text-slate-400">{cases.length}</span>
          </div>
          <div className="min-h-0 flex-1 overflow-y-auto px-3 pb-3">
            <CaseList cases={cases} selected={selected} onSelect={setSelected} />
            {patients.some((p) => !p.case_id) && (
              <>
                <div className="flex items-center justify-between px-1 pb-2 pt-4">
                  <h2 className="text-xs font-semibold uppercase tracking-wide text-slate-500">Admitted · no case yet</h2>
                  <span className="text-xs text-slate-400">{patients.filter((p) => !p.case_id).length}</span>
                </div>
                <ul className="flex flex-col gap-1" data-testid="admitted-list">
                  {patients.filter((p) => !p.case_id).map((p) => (
                    <li key={p.bed}>
                      <button
                        type="button"
                        title={`Say “create a cashless case for bed ${p.bed}”`}
                        onClick={() => { viaVoice.current = false; void send(`Create a cashless case for bed ${p.bed}`); }}
                        className="w-full rounded-lg border border-dashed border-slate-200 px-3 py-2 text-left hover:border-teal-300 hover:bg-teal-50/40"
                      >
                        <div className="flex items-center justify-between gap-2">
                          <span className="text-sm font-medium text-slate-700">Bed {p.bed}</span>
                          <span className="text-[11px] text-slate-400">{p.ward}</span>
                        </div>
                        <div className="truncate text-xs text-slate-500">{p.name}, {p.age} {p.gender[0]}</div>
                        <div className="truncate text-xs text-slate-600">{p.diagnosis}</div>
                      </button>
                    </li>
                  ))}
                </ul>
              </>
            )}
          </div>
          {agentV2 && <div className="border-t border-slate-200 p-3"><CommandsPanel userId={deskUser} example="save that as prep case" /></div>}
        </aside>

        <main className="flex min-h-0 flex-col border-r border-slate-200">
          <section className="border-b border-slate-200 bg-white px-6 pb-4 pt-5">
            <div className="flex items-center justify-between">
              <h1 className="text-sm font-semibold text-slate-700">Coordinator Desk</h1>
              <LanguageToggle value={lang} onChange={setLang} />
            </div>
            <div className="mt-4 flex flex-col items-center">
              <VoiceButton phase={sending && voice.phase === "idle" ? "processing" : voice.phase} disabled={!voice.support.stt} onStart={voice.startListening} onStop={voice.stopListening} onBargeIn={voice.cancelSpeech} />
            </div>
            <div className="mt-4 min-h-[3.5rem] rounded-xl bg-slate-50 px-4 py-3 text-center text-[15px] leading-relaxed text-slate-800" aria-live="polite" data-testid="agent-reply">
              {voice.interim && voice.phase === "listening" ? <span className="text-rose-800">“{voice.interim}”</span> : lastReply}
            </div>
            <div className="mt-3"><VoiceSupportBanner reason={voice.support.reason} /></div>
            <div className="mt-3 flex flex-wrap justify-center gap-1.5">
              {EXAMPLES.map((ex) => (
                <button key={ex} onClick={() => { viaVoice.current = false; void send(ex); }} className="rounded-full border border-slate-200 bg-white px-3 py-1 text-xs text-slate-600 hover:border-teal-300 hover:text-teal-800">
                  {ex}
                </button>
              ))}
            </div>
          </section>
          <section className="min-h-0 flex-1 overflow-y-auto px-6 py-4">
            <ConversationPanel turns={turns} interim={voice.phase === "listening" ? "" : sending ? voice.interim : ""} listening={voice.phase === "listening"} traces={agentV2} />
          </section>
          <form onSubmit={submitTyped} className="flex gap-2 border-t border-slate-200 bg-white px-4 py-3">
            <input value={typed} onChange={(e) => setTyped(e.target.value)} placeholder="Type instead…" aria-label="Type a message instead of speaking" className="flex-1 rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-teal-600 focus:outline-none focus:ring-1 focus:ring-teal-600" data-testid="type-input" />
            <Button type="submit" variant="secondary" disabled={!typed.trim() || sending} aria-label="Send">
              <SendIcon size={16} />
            </Button>
          </form>
        </main>

        <section className="min-h-0 overflow-hidden bg-white">
          {detail ? (
            <CaseDetail data={detail} onCase={(c) => { setDetail(c); refreshCases(); refreshTurns(c.id); }} onAgentText={onAgentText} />
          ) : (
            <div className="flex h-full items-center justify-center p-10">
              <EmptyState>Select a case on the left, or say “Create a cashless case for bed 204”.</EmptyState>
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
