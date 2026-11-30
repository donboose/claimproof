import { downloadFrom } from "../lib/download";
import { useCallback, useEffect, useRef, useState } from "react";
import { CaseList } from "../components/CaseList";
import { CommandsPanel } from "../components/CommandsPanel";
import { ConversationPanel } from "../components/ConversationPanel";
import { CardIcon, SendIcon, SparkIcon } from "../components/icons";
import { KpiStrip } from "../components/KpiStrip";
import { VoiceSupportBanner } from "../components/ProviderBadges";
import { DemoBanner, LanguageToggle, TopBar } from "../components/Shell";
import { useToast } from "../components/Toasts";
import { Eyebrow, cx } from "../components/ui";
import { VoiceButton } from "../components/VoiceButton";
import { api } from "../lib/api";
import type { AdmittedPatient, AgentStats, AgentTraceT, CaseDetailT, CaseSummary, ProviderStatus, ServerEvent, Turn } from "../lib/types";
import { useServerEvents } from "../lib/useEvents";
import type { VoiceLang } from "../voice/engines";
import type { VoicePhase } from "../voice/useVoice";
import { useVoice } from "../voice/useVoice";
import { CaseDetail } from "./CaseDetail";

export { LanguageToggle, Logo } from "../components/Shell";

const EXAMPLES = [
  "Create a cashless case for bed 204",
  "The one with the cancer",
  "Fetch the records",
  "Is the case ready for pre-authorization?",
  "Which cases are still pending?",
];

const PHASE: Record<VoicePhase | "thinking", { label: string; cls: string }> = {
  idle: { label: "Ready", cls: "bg-emerald-400" },
  listening: { label: "Listening", cls: "bg-rose-400" },
  processing: { label: "Thinking · calling tools", cls: "bg-violet-400" },
  thinking: { label: "Thinking · calling tools", cls: "bg-violet-400" },
  speaking: { label: "Speaking", cls: "bg-teal-400" },
};

export function AgentStatus({ phase }: { phase: VoicePhase | "thinking" }) {
  const p = PHASE[phase];
  return (
    <span className="inline-flex items-center gap-1.5 rounded-full bg-white/5 px-2 py-0.5 text-[11px] font-medium text-slate-600 ring-1 ring-slate-200">
      <span className="relative flex h-1.5 w-1.5">
        {phase !== "idle" && <span className={cx("absolute inline-flex h-full w-full animate-ping rounded-full opacity-70", p.cls)} />}
        <span className={cx("relative inline-flex h-1.5 w-1.5 rounded-full", p.cls)} />
      </span>
      {p.label}
    </span>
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
  const [traces, setTraces] = useState<Record<number, AgentTraceT>>({});
  const [stats, setStats] = useState<AgentStats | null>(null);
  const [toolCount, setToolCount] = useState(0);
  const [lastReply, setLastReply] = useState<string>("Hello! Tap the orb and tell me what you need: “Create a cashless case for bed 204”, or “the one with the cancer”.");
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
  const refreshTurns = useCallback((id: number | null) => {
    api.conversation(id).then(setTurns).catch(() => undefined);
    api.recentTraces(100).then((rows) => setTraces(Object.fromEntries(rows.map((t) => [t.turn_id, t])))).catch(() => undefined);
    api.agentStats().then(setStats).catch(() => undefined);
  }, []);

  useEffect(() => {
    api.status().then(setStatus).catch(() => toast("Can't reach the ClaimProof server.", "warning"));
    api.agentInfo().then((i) => { setAgentV2(i.version === "v2"); setToolCount(i.tools.coordinator?.length ?? 0); }).catch(() => undefined);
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
      const saved = downloadFrom(res.data);
      if (saved) toast(`Downloading ${saved}`, "success");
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

  const openFor = (bed: string) => {
    viaVoice.current = false;
    void send(`Create a cashless case for bed ${bed}`);
  };
  const phase = sending && voice.phase === "idle" ? "thinking" : voice.phase;

  return (
    <div className="flex h-screen flex-col bg-canvas text-slate-800">
      <DemoBanner status={status} />
      <TopBar active="desk" status={status}>
        <LanguageToggle value={lang} onChange={setLang} />
      </TopBar>
      <KpiStrip cases={cases} admitted={patients.length} stats={agentV2 ? stats : null} />
      <div className="grid min-h-0 flex-1 grid-cols-[300px_minmax(400px,0.9fr)_minmax(560px,1.35fr)] gap-3 p-3 pt-3">
        <aside className="flex min-h-0 flex-col">
          <div className="flex items-center justify-between px-1 pb-2">
            <div>
              <Eyebrow>Ward board</Eyebrow>
              <div className="text-[13px] font-semibold text-slate-900">Cashless claims</div>
            </div>
            <span className="tabular rounded-full bg-panel px-2 py-0.5 text-[11px] font-medium text-slate-600 ring-1 ring-line">{cases.length} claims</span>
          </div>
          <div className="min-h-0 flex-1 overflow-y-auto pr-1">
            <CaseList cases={cases} selected={selected} onSelect={setSelected} admitted={patients} onOpen={openFor} />
          </div>
        </aside>

        <main className="agent-grid dark-scroll relative flex min-h-0 flex-col overflow-hidden rounded-2xl bg-panel ring-1 ring-line">
          <div className="flex items-center justify-between border-b border-slate-100 px-4 py-2.5">
            <div className="flex items-center gap-2">
              <span className="flex h-7 w-7 items-center justify-center rounded-lg bg-gradient-to-br from-teal-400 to-indigo-500 text-white"><SparkIcon size={15} /></span>
              <div className="leading-tight">
                <div className="text-[13px] font-semibold text-slate-900">ClaimProof Copilot</div>
                <div className="text-[10.5px] text-slate-500">{agentV2 ? `Tool-calling agent · ${toolCount} tools · guardrails on` : "Rule-based assistant"}</div>
              </div>
            </div>
            <AgentStatus phase={phase} />
          </div>
          <section className="flex flex-col gap-2.5 border-b border-slate-100 px-4 pb-3 pt-3">
            <div className="flex items-center gap-3">
              <VoiceButton size="sm" phase={sending && voice.phase === "idle" ? "processing" : voice.phase} disabled={!voice.support.stt} onStart={voice.startListening} onStop={voice.stopListening} onBargeIn={voice.cancelSpeech} />
              <div className="min-w-0 flex-1">
                <div className="mb-1 flex items-center gap-2 text-[10.5px] text-slate-500">
                  <span className="font-semibold uppercase tracking-[0.08em]">Live</span>
                  {voice.support.stt && <span>Tap the orb or hold <kbd className="rounded border border-slate-300 bg-slate-50 px-1 font-sans text-slate-400">Space</kbd> to talk</span>}
                </div>
                <div className="max-h-24 overflow-y-auto rounded-xl bg-slate-50 px-3.5 py-2.5 text-[13.5px] leading-relaxed text-slate-800 ring-1 ring-inset ring-slate-200" aria-live="polite" data-testid="agent-reply">
                  {voice.interim && voice.phase === "listening" ? <span className="text-rose-700">“{voice.interim}”</span> : lastReply}
                </div>
              </div>
            </div>
            <VoiceSupportBanner reason={voice.support.reason} dark />
            <div className="-mx-4 flex gap-1.5 overflow-x-auto px-4 pb-0.5 [scrollbar-width:none]">
              {EXAMPLES.map((ex) => (
                <button key={ex} onClick={() => { viaVoice.current = false; void send(ex); }} className="shrink-0 whitespace-nowrap rounded-full bg-slate-50 px-2.5 py-1 text-[11.5px] text-slate-600 ring-1 ring-inset ring-slate-200 transition-colors hover:bg-slate-100 hover:text-white">
                  {ex}
                </button>
              ))}
            </div>
          </section>
          <section className="min-h-0 flex-1 overflow-y-auto px-4 py-4">
            <ConversationPanel turns={turns} interim={voice.phase === "listening" ? "" : sending ? voice.interim : ""} listening={voice.phase === "listening"} traces={agentV2 ? traces : {}} />
          </section>
          {agentV2 && (
            <div className="border-t border-slate-100 px-4 py-2.5">
              <CommandsPanel userId={deskUser} example="save that as prep case" onRun={(t) => { viaVoice.current = false; void send(t); }} />
            </div>
          )}
          <form onSubmit={submitTyped} className="flex gap-2 border-t border-slate-100 bg-slate-50/70 px-3 py-3">
            <input value={typed} onChange={(e) => setTyped(e.target.value)} placeholder="Type instead…" aria-label="Type a message instead of speaking" className="flex-1 rounded-xl bg-slate-50 px-3.5 py-2 text-sm text-white ring-1 ring-inset ring-slate-200 placeholder:text-slate-400 focus:outline-none focus:ring-teal-400/60" data-testid="type-input" />
            <button type="submit" disabled={!typed.trim() || sending} aria-label="Send" className="flex h-9 w-9 items-center justify-center rounded-xl bg-gradient-to-br from-teal-400 to-indigo-500 text-white transition-opacity disabled:opacity-30">
              <SendIcon size={16} />
            </button>
          </form>
        </main>

        <section className="min-h-0 overflow-hidden rounded-2xl bg-canvas">
          {detail ? (
            <CaseDetail data={detail} onCase={(c) => { setDetail(c); refreshCases(); refreshTurns(c.id); }} onAgentText={onAgentText} />
          ) : (
            <div className="flex h-full flex-col items-center justify-center gap-3 rounded-2xl border border-dashed border-slate-300 p-10 text-center">
              <span className="flex h-12 w-12 items-center justify-center rounded-2xl bg-gradient-to-br from-indigo-500 to-teal-500 text-white shadow-lg"><CardIcon size={22} /></span>
              <div className="text-[15px] font-semibold text-slate-800">No claim open</div>
              <p className="max-w-sm text-sm text-slate-500">Pick a claim on the ward board, or say “Create a cashless case for bed 204”. The patient, policy, readiness and every source show up here.</p>
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
