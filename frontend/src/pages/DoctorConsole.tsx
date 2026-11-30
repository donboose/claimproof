import { useCallback, useEffect, useRef, useState } from "react";
import { PhoneIcon, SendIcon, StethoscopeIcon } from "../components/icons";
import { ProviderBadges, VoiceSupportBanner } from "../components/ProviderBadges";
import { useToast } from "../components/Toasts";
import { Button, EmptyState, SourceChip, cx } from "../components/ui";
import { VoiceButton } from "../components/VoiceButton";
import { api } from "../lib/api";
import { formatTime } from "../lib/format";
import { CommandsPanel } from "../components/CommandsPanel";
import type { AppUser, DoctorQuestionT, DoctorReplyT, ProviderStatus } from "../lib/types";
import { useServerEvents } from "../lib/useEvents";
import type { VoiceLang } from "../voice/engines";
import { useVoice } from "../voice/useVoice";
import { LanguageToggle, Logo } from "./CoordinatorDesk";

interface Exchange {
  who: "claimproof" | "doctor";
  text: string;
}

/** Simulated doctor call: the question is spoken aloud, the doctor answers by voice, and nothing is saved until they say yes. */
export function DoctorConsole() {
  const toast = useToast();
  const [status, setStatus] = useState<ProviderStatus | null>(null);
  const [open, setOpen] = useState<DoctorQuestionT[]>([]);
  const [active, setActive] = useState<DoctorQuestionT | null>(null);
  const [inCall, setInCall] = useState(false);
  const [lang, setLang] = useState<VoiceLang>("auto");
  const [log, setLog] = useState<Exchange[]>([]);
  const [last, setLast] = useState<DoctorReplyT | null>(null);
  const [typed, setTyped] = useState("");
  const [sending, setSending] = useState(false);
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
          if (q.status === "pending") {
            setActive(q);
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

  const say = async (text: string, bcp47: string, listenAfter: boolean) => {
    setLog((l) => [...l, { who: "claimproof", text }]);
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
        await say(res.reply, res.language, viaVoice && (res.awaiting_confirmation || res.reply.trim().endsWith("?")));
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

  return (
    <div className="min-h-screen bg-slate-100">
      <header className="flex items-center justify-between border-b border-slate-200 bg-white px-5 py-2.5">
        <Logo />
        <div className="flex items-center gap-3">
          <span className="hidden text-xs text-slate-500 md:inline">Simulated doctor channel · phone calls are out of scope</span>
          <ProviderBadges status={status} />
        </div>
      </header>
      <div className="mx-auto flex max-w-xl flex-col gap-4 px-4 py-6">
        <div className="flex items-center justify-between">
          <h1 className="flex items-center gap-2 text-base font-semibold text-slate-800"><StethoscopeIcon size={18} /> Doctor Console</h1>
          <div className="flex items-center gap-2">
            {agentV2 && doctors.length > 0 && (
              <select value={doctorId ?? ""} onChange={(e) => pickDoctor(Number(e.target.value))} aria-label="Signed in as" className="rounded-lg border border-slate-300 bg-white px-2 py-1 text-sm" data-testid="doctor-picker">
                {doctors.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}
              </select>
            )}
            <LanguageToggle value={lang} onChange={setLang} />
          </div>
        </div>
        <VoiceSupportBanner reason={voice.support.reason} />

        {agentV2 && (
          <section className="rounded-2xl bg-white p-4 shadow-sm ring-1 ring-slate-200" data-testid="doctor-assistant">
            <p className="text-sm text-slate-600">Talk to ClaimProof hands-free: “what's pending?”, “next”, answer a question, “for 204 the duration is two days”, “add a note…”, “tell the desk…”, “later”.</p>
            {log.length > 0 && (
              <div className="mt-3 flex max-h-80 flex-col gap-2 overflow-y-auto">
                {log.map((x, i) => (
                  <div key={i} className={cx("max-w-[90%] rounded-2xl px-3 py-2 text-sm", x.who === "doctor" ? "ml-auto rounded-br-md bg-teal-700 text-white" : "rounded-bl-md bg-slate-50 text-slate-800 ring-1 ring-slate-200")}>{x.text}</div>
                ))}
              </div>
            )}
            {voice.phase === "listening" && voice.interim && <div className="ml-auto mt-2 max-w-[90%] rounded-2xl border border-dashed border-rose-300 bg-rose-50 px-3 py-2 text-sm text-rose-900">{voice.interim}</div>}
            <div className="mt-3 flex flex-col items-center gap-3">
              <VoiceButton size="md" phase={sending && voice.phase === "idle" ? "processing" : voice.phase} disabled={!voice.support.stt} onStart={voice.startListening} onStop={voice.stopListening} onBargeIn={voice.cancelSpeech} />
              <form onSubmit={(e) => { e.preventDefault(); const t = typed; setTyped(""); void answer(t, false); }} className="flex w-full gap-2">
                <input value={typed} onChange={(e) => setTyped(e.target.value)} placeholder="Type instead…" aria-label="Type to ClaimProof" className="flex-1 rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-teal-600 focus:outline-none focus:ring-1 focus:ring-teal-600" data-testid="doctor-agent-input" />
                <Button type="submit" disabled={!typed.trim() || sending} aria-label="Send"><SendIcon size={16} /></Button>
              </form>
            </div>
          </section>
        )}

        {!active && agentV2 ? null : !active ? (
          <div className="rounded-2xl bg-white p-8 shadow-sm"><EmptyState>No requests right now. When the insurance desk says “Ask the doctor”, the request rings here.</EmptyState></div>
        ) : (
          <article className="overflow-hidden rounded-2xl bg-white shadow-sm ring-1 ring-slate-200" data-testid="doctor-card">
            <div className={cx("flex items-center gap-3 px-5 py-4 text-white", active.status === "confirmed" ? "bg-emerald-600" : "bg-teal-700")}>
              <span className={cx("flex h-10 w-10 items-center justify-center rounded-full bg-white/15", !inCall && active.status === "pending" && "animate-pulse")}><PhoneIcon size={20} /></span>
              <div className="min-w-0">
                <div className="text-xs uppercase tracking-wide text-teal-100">{active.status === "confirmed" ? "Saved" : active.purpose === "correction" ? "Correction" : "Incoming ClaimProof request"}</div>
                <div className="truncate text-base font-semibold">
                  Bed {active.case?.bed_number} · {active.case?.patient_name}
                  {active.case?.age ? `, ${active.case.age}${active.case.gender ? active.case.gender[0] : ""}` : ""}
                </div>
                <div className="truncate text-sm text-teal-50">{active.case?.diagnosis?.replace(" (provisional)", "") ?? "Diagnosis pending"}</div>
              </div>
              <span className="ml-auto text-xs text-teal-100">{formatTime(active.asked_at)}</span>
            </div>

            <div className="px-5 py-4">
              <p className="text-[15px] leading-relaxed text-slate-800">{active.question_text}</p>
              {!agentV2 && !inCall && active.status !== "confirmed" && (
                <Button variant="primary" className="mt-4 w-full !py-2.5 text-base" onClick={startCall} data-testid="answer">
                  <PhoneIcon size={18} /> Answer
                </Button>
              )}
              {!inCall && active.status === "confirmed" && <p className="mt-3 text-sm text-emerald-700">Saved. Need a correction? Just say it, e.g. “Actually, two days, not since yesterday.”</p>}
            </div>

            {!agentV2 && (inCall || log.length > 0) && (
              <div className="border-t border-slate-100 bg-slate-50/70 px-5 py-4">
                <div className="flex flex-col gap-2">
                  {log.map((x, i) => (
                    <div key={i} className={cx("max-w-[90%] rounded-2xl px-3 py-2 text-sm", x.who === "doctor" ? "ml-auto rounded-br-md bg-teal-700 text-white" : "rounded-bl-md bg-white text-slate-800 ring-1 ring-slate-200")}>
                      {x.text}
                    </div>
                  ))}
                  {voice.phase === "listening" && voice.interim && <div className="ml-auto max-w-[90%] rounded-2xl border border-dashed border-rose-300 bg-rose-50 px-3 py-2 text-sm text-rose-900">{voice.interim}</div>}
                </div>
              </div>
            )}

            {(Object.keys(proposed).length > 0 || (active.confirm_items?.length ?? 0) > 0) && (
              <div className="border-t border-slate-100 px-5 py-4">
                <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-500">{awaitingYes ? "Will be saved when you say “yes / haan”" : active.status === "confirmed" ? "Confirmed by you" : "From the notes, for your confirmation"}</h3>
                <dl className="mt-2 flex flex-col gap-2 text-sm">
                  {Object.entries(proposed).map(([k, v]) => (
                    <div key={k} className="rounded-lg bg-amber-50 px-3 py-2 ring-1 ring-amber-200">
                      <dt className="text-[11px] font-medium text-amber-800">{active.field_labels?.[k] ?? k.replaceAll("_", " ")} · your words</dt>
                      <dd className="text-slate-900">{v}</dd>
                    </div>
                  ))}
                  {active.purpose !== "correction" &&
                    active.confirm_items?.map((it) => (
                      <div key={it.key} className="flex items-start gap-2 rounded-lg bg-slate-50 px-3 py-2">
                        <div className="min-w-0 flex-1">
                          <dt className="text-[11px] font-medium text-slate-500">{it.label}</dt>
                          <dd className="text-slate-800">{it.value}</dd>
                        </div>
                        <SourceChip source={it.source_type} />
                      </div>
                    ))}
                </dl>
              </div>
            )}

            {!agentV2 && <div className="flex flex-col items-center gap-3 border-t border-slate-100 px-5 py-5">
              <VoiceButton size="md" phase={sending && voice.phase === "idle" ? "processing" : voice.phase} disabled={!voice.support.stt} onStart={voice.startListening} onStop={voice.stopListening} onBargeIn={voice.cancelSpeech} />
              <div className="flex gap-2">
                {awaitingYes && <Button onClick={() => void answer("Haan, sahi hai", false)} disabled={sending}>Haan, sahi hai</Button>}
                {active.status !== "confirmed" && <Button variant="ghost" onClick={() => void answer("Skip, baad mein", false)} disabled={sending}>Skip / baad mein</Button>}
              </div>
              <form onSubmit={(e) => { e.preventDefault(); const t = typed; setTyped(""); void answer(t, false); }} className="flex w-full gap-2">
                <input value={typed} onChange={(e) => setTyped(e.target.value)} placeholder="Type instead…" aria-label="Type the doctor's answer" className="flex-1 rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-teal-600 focus:outline-none focus:ring-1 focus:ring-teal-600" data-testid="doctor-input" />
                <Button type="submit" disabled={!typed.trim() || sending} aria-label="Send"><SendIcon size={16} /></Button>
              </form>
            </div>}
          </article>
        )}

        {others.length > 0 && (
          <div className="rounded-2xl bg-white p-4 shadow-sm ring-1 ring-slate-200">
            <h2 className="text-xs font-semibold uppercase tracking-wide text-slate-500">Other requests</h2>
            <ul className="mt-2 divide-y divide-slate-100">
              {others.map((q) => (
                <li key={q.id}>
                  <button className="flex w-full items-center justify-between py-2 text-left text-sm hover:text-teal-800" onClick={() => { setActive(q); setLog([]); setLast(null); setInCall(false); }}>
                    <span>Bed {q.case?.bed_number} · {q.case?.patient_name}</span>
                    <span className="text-xs text-slate-400">{q.status === "skipped" ? "skipped earlier" : q.status.replaceAll("_", " ")}</span>
                  </button>
                </li>
              ))}
            </ul>
          </div>
        )}
        {agentV2 && <CommandsPanel userId={doctorId} example="save that as my round" />}
        <p className="text-center text-xs text-slate-400">ClaimProof records the doctor's exact words as the source. Nothing is saved until you confirm.</p>
      </div>
    </div>
  );
}
