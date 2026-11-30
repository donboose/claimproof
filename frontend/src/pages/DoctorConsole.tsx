import { useCallback, useEffect, useRef, useState } from "react";
import { CommandsPanel } from "../components/CommandsPanel";
import { AgentBubble, UserBubble } from "../components/ConversationPanel";
import { ClockIcon, PhoneIcon, SendIcon, SparkIcon, StethoscopeIcon } from "../components/icons";
import { VoiceSupportBanner } from "../components/ProviderBadges";
import { LanguageToggle, TopBar } from "../components/Shell";
import { useToast } from "../components/Toasts";
import { Avatar, Button, EmptyState, Eyebrow, SourceChip, cx } from "../components/ui";
import { VoiceButton } from "../components/VoiceButton";
import { api } from "../lib/api";
import { formatTime } from "../lib/format";
import type { AgentTraceT, AppUser, DoctorQuestionT, DoctorReplyT, ProviderStatus } from "../lib/types";
import { useServerEvents } from "../lib/useEvents";
import type { VoiceLang } from "../voice/engines";
import { useVoice } from "../voice/useVoice";
import { AgentStatus } from "./CoordinatorDesk";

interface Exchange {
  who: "claimproof" | "doctor";
  text: string;
  trace?: AgentTraceT;
}

const Q_STATUS: Record<string, { label: string; cls: string }> = {
  pending: { label: "Waiting for you", cls: "bg-sky-50 text-sky-700 ring-sky-200" },
  answered_awaiting_confirmation: { label: "Say yes to save", cls: "bg-amber-50 text-amber-800 ring-amber-200" },
  skipped: { label: "Skipped earlier", cls: "bg-rose-50 text-rose-700 ring-rose-200" },
  confirmed: { label: "Saved", cls: "bg-emerald-50 text-emerald-700 ring-emerald-200" },
};

/** Simulated doctor call: the question is spoken aloud, the doctor answers by voice, and nothing is saved until they say yes. */
export function DoctorConsole() {
  const toast = useToast();
  const [status, setStatus] = useState<ProviderStatus | null>(null);
  const [open, setOpen] = useState<DoctorQuestionT[]>([]);
  const [recent, setRecent] = useState<DoctorQuestionT[]>([]);
  const [active, setActive] = useState<DoctorQuestionT | null>(null);
  const [inCall, setInCall] = useState(false);
  const [lang, setLang] = useState<VoiceLang>("auto");
  const [log, setLog] = useState<Exchange[]>([]);
  const [last, setLast] = useState<DoctorReplyT | null>(null);
  const [typed, setTyped] = useState("");
  const [sending, setSending] = useState(false);
  const sendingRef = useRef(false);
  sendingRef.current = sending;
  const [agentV2, setAgentV2] = useState(false);
  const [doctors, setDoctors] = useState<AppUser[]>([]);
  const [doctorId, setDoctorId] = useState<number | null>(() => Number(localStorage.getItem("claimproof.doctor")) || null);
  const doctorRef = useRef(doctorId);
  doctorRef.current = doctorId;
  const v2Ref = useRef(agentV2);
  v2Ref.current = agentV2;
  const activeRef = useRef<DoctorQuestionT | null>(null);
  activeRef.current = active;
  const inCallRef = useRef(inCall);
  inCallRef.current = inCall;

  const refresh = useCallback(async () => {
    try {
      const q = await api.doctorQueue(v2Ref.current ? doctorRef.current : null);
      setOpen(q.open);
      setRecent(q.recent);
      const cur = activeRef.current;
      if (cur) {
        const fresh = await api.doctorQuestion(cur.id);
        setActive(fresh);
      } else if (q.open.length) {
        setActive(q.open[0]);
      }
      if (cur && v2Ref.current && !q.open.some((x) => x.id === cur.id) && !q.recent.some((x) => x.id === cur.id)) setActive(q.open[0] ?? null);
    } catch {
      /* server unreachable: keep last state */
    }
  }, []);

  useEffect(() => {
    api.status().then(setStatus).catch(() => undefined);
    api.agentInfo().then((i) => {
      setAgentV2(i.version === "v2");
      v2Ref.current = i.version === "v2";
      void refresh();
    }).catch(() => void refresh());
    api.users("doctor").then((d) => {
      setDoctors(d);
      if (!d.some((x) => x.id === doctorRef.current) && d[0]) setDoctorId(d[0].id);
    }).catch(() => undefined);
  }, [refresh]);

  const pickDoctor = (id: number) => {
    localStorage.setItem("claimproof.doctor", String(id));
    doctorRef.current = id;
    setDoctorId(id);
    setActive(null);
    setLog([]);
    setLast(null);
    void refresh();
  };

  useServerEvents((e) => {
    if (e.type === "doctor_question" || e.type === "case_updated") {
      if (e.type === "doctor_question" && !inCallRef.current && e.question_id && e.question_id !== activeRef.current?.id) {
        api.doctorQuestion(e.question_id).then((q) => {
          if (q.status !== "pending") return;
          // A follow-up for the same patient (or one arriving mid-request) continues the conversation; a new patient's request starts fresh.
          const continues = sendingRef.current || v2Ref.current || (activeRef.current && activeRef.current.case_id === q.case_id);
          setActive(q);
          if (!continues) {
            setLog([]);
            setLast(null);
          }
        }).catch(() => undefined);
      }
      void refresh();
    }
  });

  const voice = useVoice({
    serverStt: Boolean(status?.stt.server_side),
    serverTts: Boolean(status?.tts.server_side),
    lang,
    onFinal: (t) => void answer(t, true),
    onToast: toast,
  });

  const say = async (text: string, bcp47: string, listenAfter: boolean, trace?: AgentTraceT) => {
    setLog((l) => [...l, { who: "claimproof", text, trace }]);
    const res = await voice.speak(text, bcp47);
    if (listenAfter && res !== "cancelled" && voice.support.stt) voice.startListening();
  };

  const startCall = async () => {
    if (!active) return;
    setInCall(true);
    setLog([]);
    setLast(null);
    const text = active.status === "answered_awaiting_confirmation" && active.readback_text ? active.readback_text : active.question_text;
    await say(text, "en-IN", true);
  };

  const answer = async (text: string, viaVoice: boolean) => {
    const t = text.trim();
    if (!t) return;
    setSending(true);
    setLog((l) => [...l, { who: "doctor", text: t }]);
    if (v2Ref.current) {
      try {
        const res = await api.doctorAgent(t, doctorRef.current, lang);
        voice.setInterim("");
        voice.markIdle();
        setLast(null);
        const qid = res.data?.question_id as number | null | undefined;
        if (qid) setActive(await api.doctorQuestion(qid));
        void refresh();
        const trace = (await api.traces(res.turn_id).catch(() => []))[0];
        await say(res.reply, res.language, viaVoice && (res.awaiting_confirmation || res.reply.trim().endsWith("?")), trace);
      } catch (e) {
        voice.markIdle();
        toast(e instanceof Error ? e.message : "Could not send that", "warning");
      } finally {
        setSending(false);
      }
      return;
    }
    try {
      const res = await api.doctorAnswer(t, activeRef.current?.id ?? null, lang);
      voice.setInterim("");
      voice.markIdle();
      setLast(res);
      if (res.question_id) {
        const q = await api.doctorQuestion(res.question_id);
        setActive(q);
      }
      void refresh();
      await say(res.reply, res.language, viaVoice && !res.done);
      if (res.done) setInCall(false);
    } catch (e) {
      voice.markIdle();
      toast(e instanceof Error ? e.message : "Could not send the answer", "warning");
    } finally {
      setSending(false);
    }
  };

  const others = open.filter((q) => q.id !== active?.id);
  const proposed = last?.proposed_values ?? active?.proposed_values ?? {};
  const awaitingYes = active?.status === "answered_awaiting_confirmation";
  const me = doctors.find((d) => d.id === doctorId);
  const phase = sending && voice.phase === "idle" ? "thinking" : voice.phase;
  const pick = (q: DoctorQuestionT) => { setActive(q); if (!agentV2) { setLog([]); setLast(null); setInCall(false); } };

  const stream = (
    <div className="flex flex-col gap-3.5">
      {log.length === 0 && <EmptyState dark>{agentV2 ? "Say “what's pending for me?” to start your round." : active ? "Answer to hear the request, then reply by voice." : "No requests right now."}</EmptyState>}
      {log.map((x, i) => (x.who === "doctor" ? <UserBubble key={i} who="You">{x.text}</UserBubble> : <AgentBubble key={i} trace={x.trace}>{x.text}</AgentBubble>))}
      {voice.phase === "listening" && voice.interim && <div className="ml-auto max-w-[85%] rounded-2xl rounded-br-md border border-dashed border-rose-400/50 bg-rose-500/10 px-3.5 py-2 text-[13.5px] text-rose-100">{voice.interim}</div>}
    </div>
  );

  const requestCard = active ? (
    <article className="overflow-hidden rounded-2xl border border-line bg-white shadow-[0_1px_2px_rgba(15,23,42,0.04)]" data-testid={agentV2 ? "doctor-card" : undefined}>
      <div className={cx("relative overflow-hidden px-4 py-3.5 text-white", active.status === "confirmed" ? "bg-gradient-to-br from-emerald-600 to-teal-600" : "bg-gradient-to-br from-teal-600 via-cyan-700 to-indigo-700")}>
        <div className="pointer-events-none absolute -right-8 -top-10 h-32 w-32 rounded-full bg-white/10" />
        <div className="relative flex items-center gap-3">
          <span className={cx("flex h-10 w-10 items-center justify-center rounded-full bg-white/15", !inCall && active.status === "pending" && "animate-orb-pulse")}><PhoneIcon size={19} /></span>
          <div className="min-w-0 flex-1">
            <div className="text-[10px] font-semibold uppercase tracking-[0.12em] text-white/70">{active.status === "confirmed" ? "Saved" : active.purpose === "correction" ? "Correction" : "ClaimProof request"}</div>
            <div className="truncate text-[15px] font-semibold">
              <span className="mr-1.5 rounded bg-white/20 px-1.5 py-px font-mono text-[11px]"><span className="sr-only">Bed </span>{active.case?.bed_number}</span>
              {active.case?.patient_name}
              {active.case?.age ? <span className="font-normal text-white/80">, {active.case.age}{active.case.gender ? active.case.gender[0] : ""}</span> : null}
            </div>
            <div className="truncate text-[12.5px] text-white/80">{active.case?.diagnosis?.replace(" (provisional)", "").replace(/^\?\s*/, "") ?? "Diagnosis pending"}</div>
          </div>
          <span className="flex items-center gap-1 text-[11px] text-white/70"><ClockIcon size={12} />{formatTime(active.asked_at)}</span>
        </div>
      </div>
      <div className="px-4 py-3.5">
        <Eyebrow>Question</Eyebrow>
        <p className="mt-1 text-[14px] leading-relaxed text-slate-800">{active.question_text}</p>
        {!agentV2 && !inCall && active.status !== "confirmed" && (
          <Button variant="primary" className="mt-3 w-full !py-2.5 text-base" onClick={startCall} data-testid="answer">
            <PhoneIcon size={18} /> Answer
          </Button>
        )}
        {active.status === "confirmed" && <p className="mt-3 text-sm text-emerald-700">Saved. Need a correction? Just say it, e.g. “Actually, two days, not since yesterday.”</p>}
      </div>
      {(Object.keys(proposed).length > 0 || (active.confirm_items?.length ?? 0) > 0) && (
        <div className="border-t border-slate-100 px-4 py-3.5">
          <div className="flex items-center justify-between">
            <Eyebrow>{awaitingYes ? "Will be saved when you say “yes / haan”" : active.status === "confirmed" ? "Confirmed by you" : "From the notes, for your confirmation"}</Eyebrow>
            {awaitingYes && <span className="rounded-full bg-amber-50 px-2 py-0.5 text-[10.5px] font-medium text-amber-800 ring-1 ring-inset ring-amber-200">Not saved yet</span>}
          </div>
          <dl className="mt-2 flex flex-col gap-1.5 text-sm">
            {Object.entries(proposed).map(([k, v]) => (
              <div key={k} className="relative rounded-lg bg-amber-50/70 py-2 pl-3.5 pr-3 ring-1 ring-inset ring-amber-200">
                <span className="absolute inset-y-2 left-0 w-[3px] rounded-r bg-amber-400" />
                <dt className="text-[11px] font-medium text-amber-800">{active.field_labels?.[k] ?? k.replaceAll("_", " ")} · your words</dt>
                <dd className="text-slate-900">{v}</dd>
              </div>
            ))}
            {active.purpose !== "correction" &&
              active.confirm_items?.map((it) => (
                <div key={it.key} className="flex items-start gap-2 rounded-lg bg-slate-50 px-3 py-2">
                  <div className="min-w-0 flex-1">
                    <dt className="text-[11px] font-medium text-slate-500">{it.label}</dt>
                    <dd className="text-[13px] text-slate-800">{it.value}</dd>
                  </div>
                  <SourceChip source={it.source_type} />
                </div>
              ))}
          </dl>
        </div>
      )}
    </article>
  ) : (
    <div className="flex flex-col items-center gap-2 rounded-2xl border border-dashed border-slate-300 p-8 text-center">
      <span className="flex h-11 w-11 items-center justify-center rounded-2xl bg-teal-50 text-teal-600"><StethoscopeIcon size={20} /></span>
      <div className="text-sm font-semibold text-slate-700">No open request</div>
      <p className="text-xs text-slate-500">When the insurance desk says “Ask the doctor”, the request rings here.</p>
    </div>
  );

  return (
    <div className="flex h-screen flex-col bg-canvas text-slate-800">
      <TopBar active="doctor" status={status}>
        {agentV2 && doctors.length > 0 && (
          <label className="flex items-center gap-2 rounded-lg bg-white/[0.04] py-0.5 pl-2 pr-1 ring-1 ring-white/10">
            <span className="text-[10px] uppercase tracking-wider text-slate-500">Signed in</span>
            <select value={doctorId ?? ""} onChange={(e) => pickDoctor(Number(e.target.value))} aria-label="Signed in as" className="rounded-md bg-transparent py-1 text-[12.5px] font-medium text-white focus:outline-none [&>option]:text-slate-900" data-testid="doctor-picker">
              {doctors.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}
            </select>
          </label>
        )}
        <LanguageToggle value={lang} onChange={setLang} />
      </TopBar>
      <div className="grid min-h-0 flex-1 grid-cols-[290px_minmax(420px,1fr)_minmax(380px,0.9fr)] gap-3 p-3" data-testid={agentV2 ? undefined : "doctor-card"}>
        <aside className="flex min-h-0 flex-col gap-3 overflow-y-auto pr-1">
          <div className="rounded-2xl border border-line bg-white p-4 shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
            <div className="flex items-center gap-3">
              <Avatar name={me?.name ?? "Doctor"} size={44} />
              <div className="min-w-0">
                <Eyebrow>On the ward</Eyebrow>
                <div className="truncate text-[15px] font-semibold text-slate-900">{agentV2 ? me?.name ?? "Doctor" : "Treating doctor"}</div>
              </div>
            </div>
            <div className="mt-3 grid grid-cols-3 gap-2 text-center">
              {[
                { n: open.filter((q) => q.status === "pending").length, l: "Waiting", c: "text-sky-600" },
                { n: open.filter((q) => q.status === "answered_awaiting_confirmation").length, l: "Need yes", c: "text-amber-600" },
                { n: recent.length, l: "Confirmed", c: "text-emerald-600" },
              ].map((x) => (
                <div key={x.l} className="rounded-lg bg-slate-50 py-1.5">
                  <div className={cx("tabular text-lg font-semibold", x.c)}>{x.n}</div>
                  <div className="text-[10.5px] text-slate-500">{x.l}</div>
                </div>
              ))}
            </div>
          </div>
          <div>
            <div className="flex items-center justify-between px-1 pb-1.5"><Eyebrow>Rounds queue</Eyebrow><span className="tabular text-[11px] text-slate-400">{open.length}</span></div>
            <ul className="flex flex-col gap-1.5">
              {open.map((q) => (
                <li key={q.id}>
                  <button onClick={() => pick(q)} className={cx("w-full rounded-xl border bg-white px-3 py-2.5 text-left transition-all", active?.id === q.id ? "border-teal-500 shadow-[0_0_0_3px_rgba(20,184,166,0.15)]" : "border-line hover:border-slate-300")}>
                    <div className="flex items-center gap-1.5">
                      <span className="rounded bg-slate-900 px-1.5 py-px font-mono text-[10.5px] font-semibold text-white"><span className="sr-only">Bed </span>{q.case?.bed_number}</span>
                      <span className="truncate text-[13px] font-semibold text-slate-900">{q.case?.patient_name}</span>
                    </div>
                    <div className="mt-0.5 truncate text-[11.5px] text-slate-500">{q.case?.diagnosis?.replace(" (provisional)", "").replace(/^\?\s*/, "")}</div>
                    <div className="mt-1.5 flex items-center gap-1.5">
                      <span className={cx("rounded-full px-2 py-0.5 text-[10.5px] font-medium ring-1 ring-inset", Q_STATUS[q.status]?.cls)}>{Q_STATUS[q.status]?.label ?? q.status}</span>
                      <span className="ml-auto text-[10.5px] text-slate-400">{formatTime(q.asked_at)}</span>
                    </div>
                  </button>
                </li>
              ))}
              {open.length === 0 && <li className="rounded-xl border border-dashed border-slate-300 px-3 py-4 text-center text-xs text-slate-400">Queue clear.</li>}
            </ul>
          </div>
          {recent.length > 0 && (
            <div>
              <div className="px-1 pb-1.5"><Eyebrow>Recently confirmed</Eyebrow></div>
              <ul className="flex flex-col divide-y divide-slate-100 overflow-hidden rounded-xl border border-line bg-white">
                {recent.map((q) => (
                  <li key={q.id} className="flex items-center gap-2 px-3 py-2 text-[12px]">
                    <span className="h-1.5 w-1.5 rounded-full bg-emerald-500" />
                    <span className="font-mono text-[11px] text-slate-500">{q.case?.bed_number}</span>
                    <span className="truncate text-slate-700">{q.case?.patient_name}</span>
                    <span className="ml-auto text-[10.5px] text-slate-400">{formatTime(q.resolved_at)}</span>
                  </li>
                ))}
              </ul>
            </div>
          )}
          {others.length > 0 && <span className="sr-only">{others.length} other requests</span>}
        </aside>

        <main className="agent-grid dark-scroll flex min-h-0 flex-col overflow-hidden rounded-2xl bg-ink-900 ring-1 ring-ink-700" data-testid={agentV2 ? "doctor-assistant" : undefined}>
          <div className="flex items-center justify-between border-b border-white/[0.07] px-4 py-2.5">
            <div className="flex items-center gap-2">
              <span className="flex h-7 w-7 items-center justify-center rounded-lg bg-gradient-to-br from-teal-400 to-indigo-500 text-white"><SparkIcon size={15} /></span>
              <div className="leading-tight">
                <div className="text-[13px] font-semibold text-white">Ward copilot</div>
                <div className="text-[10.5px] text-slate-500">{agentV2 ? "Hands-free · nothing saved without your yes" : "Voice call · nothing saved without your yes"}</div>
              </div>
            </div>
            <AgentStatus phase={phase} />
          </div>
          <div className="flex flex-col items-center gap-2 border-b border-white/[0.07] px-5 py-4">
            <VoiceButton size="md" phase={sending && voice.phase === "idle" ? "processing" : voice.phase} disabled={!voice.support.stt} onStart={voice.startListening} onStop={voice.stopListening} onBargeIn={voice.cancelSpeech} />
            <VoiceSupportBanner reason={voice.support.reason} dark />
            {agentV2 && <p className="max-w-md text-center text-[11.5px] text-slate-500">“What's pending?” · “next” · answer in Hindi or English · “for 204 it's two days” · “add a note…” · “tell the desk…” · “later”</p>}
          </div>
          <section className="min-h-0 flex-1 overflow-y-auto px-4 py-4">{stream}</section>
          {agentV2 && <div className="border-t border-white/[0.07] px-4 py-2.5"><CommandsPanel userId={doctorId} example="save that as my round" onRun={(t) => void answer(t, false)} /></div>}
          {!agentV2 && active && (
            <div className="flex justify-center gap-2 border-t border-white/[0.07] px-4 py-2.5">
              {awaitingYes && <Button variant="agent" onClick={() => void answer("Haan, sahi hai", false)} disabled={sending}>Haan, sahi hai</Button>}
              {active.status !== "confirmed" && <Button variant="agent" onClick={() => void answer("Skip, baad mein", false)} disabled={sending}>Skip / baad mein</Button>}
            </div>
          )}
          <form onSubmit={(e) => { e.preventDefault(); const t = typed; setTyped(""); void answer(t, false); }} className="flex gap-2 border-t border-white/[0.07] bg-ink-950/40 px-3 py-3">
            <input value={typed} onChange={(e) => setTyped(e.target.value)} placeholder="Type instead…" aria-label={agentV2 ? "Type to ClaimProof" : "Type the doctor's answer"} className="flex-1 rounded-xl bg-white/[0.05] px-3.5 py-2 text-sm text-white ring-1 ring-inset ring-white/10 placeholder:text-slate-500 focus:outline-none focus:ring-teal-400/60" data-testid={agentV2 ? "doctor-agent-input" : "doctor-input"} />
            <button type="submit" disabled={!typed.trim() || sending} aria-label="Send" className="flex h-9 w-9 items-center justify-center rounded-xl bg-gradient-to-br from-teal-400 to-indigo-500 text-white transition-opacity disabled:opacity-30">
              <SendIcon size={16} />
            </button>
          </form>
        </main>

        <section className="flex min-h-0 flex-col gap-3 overflow-y-auto pr-1">
          <div className="flex items-center justify-between px-1"><Eyebrow>Active request</Eyebrow>{active && <span className={cx("rounded-full px-2 py-0.5 text-[10.5px] font-medium ring-1 ring-inset", Q_STATUS[active.status]?.cls)}>{Q_STATUS[active.status]?.label ?? active.status}</span>}</div>
          {requestCard}
          <p className="px-1 text-[11px] leading-relaxed text-slate-400">ClaimProof records your exact words as the source. Clinical values are saved only after your own “yes”; the desk cannot confirm them for you.</p>
        </section>
      </div>
    </div>
  );
}
