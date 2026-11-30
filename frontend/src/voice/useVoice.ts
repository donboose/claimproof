import { useCallback, useEffect, useRef, useState } from "react";
import { BrowserStt, BrowserTts, ServerStt, ServerTts, browserSttCtor, isBrave, type SttEngine, type TtsEngine, type VoiceLang } from "./engines";

export type VoicePhase = "idle" | "listening" | "processing" | "speaking";

export interface VoiceSupport {
  stt: boolean;
  reason: string | null;
  micDenied: boolean;
}

interface Options {
  serverStt: boolean;
  serverTts: boolean;
  lang: VoiceLang;
  onFinal: (text: string, language: string | null) => void;
  onToast: (message: string, kind?: "info" | "warning") => void;
}

/** Voice state machine shared by the coordinator desk and the doctor console. */
export function useVoice({ serverStt, serverTts, lang, onFinal, onToast }: Options) {
  const [phase, setPhase] = useState<VoicePhase>("idle");
  const [interim, setInterim] = useState("");
  const [micDenied, setMicDenied] = useState(false);
  const [sttFallback, setSttFallback] = useState(false);
  const [ttsFallback, setTtsFallback] = useState(false);
  const noHindiWarned = useRef(false);
  const onFinalRef = useRef(onFinal);
  onFinalRef.current = onFinal;
  const toastRef = useRef(onToast);
  toastRef.current = onToast;

  const stt = useRef<SttEngine>(new BrowserStt());
  const tts = useRef<TtsEngine>(new BrowserTts());
  const browserTts = useRef(new BrowserTts());
  const useServerStt = serverStt && !sttFallback;
  const useServerTts = serverTts && !ttsFallback;

  useEffect(() => {
    stt.current = useServerStt ? new ServerStt() : new BrowserStt();
  }, [useServerStt]);
  useEffect(() => {
    tts.current = useServerTts ? new ServerTts() : browserTts.current;
  }, [useServerTts]);

  useEffect(() => {
    // Warm up the voice list (Chrome loads it asynchronously).
    if ("speechSynthesis" in window) {
      window.speechSynthesis.getVoices();
      window.speechSynthesis.onvoiceschanged = () => window.speechSynthesis.getVoices();
    }
    navigator.permissions?.query({ name: "microphone" as PermissionName }).then((p) => {
      setMicDenied(p.state === "denied");
      p.onchange = () => setMicDenied(p.state === "denied");
    }).catch(() => undefined);
  }, []);

  const browserSupported = Boolean(browserSttCtor()) && !isBrave();
  const support: VoiceSupport = {
    stt: useServerStt ? Boolean(navigator.mediaDevices?.getUserMedia) : browserSupported,
    micDenied,
    reason: micDenied
      ? "Microphone access is blocked. Allow it in the address bar, or type below."
      : useServerStt || browserSupported
        ? null
        : "Voice needs Chrome or Edge, or type below. (Or set SARVAM_API_KEY for server-side speech.)",
  };

  const cancelSpeech = useCallback(() => {
    tts.current.cancel();
    browserTts.current.cancel();
  }, []);

  const stopListening = useCallback(() => {
    stt.current.stop();
  }, []);

  const startListening = useCallback(() => {
    cancelSpeech(); // barge-in: stop any playback the moment the user wants to talk
    setInterim("");
    setPhase("listening");
    const engine = stt.current;
    let gotFinal = false;
    engine.start(lang, {
      onInterim: (t) => setInterim(t),
      onFinal: (t, l) => {
        gotFinal = true;
        setInterim(t);
        setPhase("processing");
        onFinalRef.current(t, l);
      },
      onError: (code, message) => {
        if (code === "not-allowed" || code === "service-not-allowed") {
          setMicDenied(true);
          toastRef.current("Microphone permission denied. Allow it in the address bar, or type below.", "warning");
        } else if (code === "no-speech") {
          toastRef.current("I didn't hear anything. Tap the mic and speak again.");
        } else if (code === "server_failed" && engine.kind === "server") {
          setSttFallback(true);
          toastRef.current("Server speech-to-text failed — switched to browser voice.", "warning");
        } else if (code === "network") {
          toastRef.current("The browser's speech service is unreachable. Type below, or try again.", "warning");
        } else if (code !== "aborted") {
          toastRef.current(message || "Voice input failed. You can type instead.", "warning");
        }
      },
      onEnd: () => {
        if (!gotFinal) setPhase("idle");
      },
    });
  }, [cancelSpeech, lang]);

  const toggle = useCallback(() => {
    if (phase === "listening") stopListening();
    else startListening();
  }, [phase, startListening, stopListening]);

  /** Speak a reply. Resolves when finished (or interrupted). Falls back to browser TTS, then text-only. */
  const speak = useCallback(async (text: string, bcp47: string) => {
    if (!text) return "failed" as const;
    setPhase("speaking");
    let result = await tts.current.speak(text, bcp47);
    if (result === "failed" && tts.current.kind === "server") {
      setTtsFallback(true);
      toastRef.current("Server text-to-speech failed — using the browser voice.", "warning");
      result = await browserTts.current.speak(text, bcp47);
    }
    if (result === "no_voice" && !noHindiWarned.current) {
      noHindiWarned.current = true;
      toastRef.current(bcp47.startsWith("hi") ? "No Hindi voice is installed in this browser — showing the reply as text." : "No speech voice available — showing the reply as text.");
    }
    setPhase((p) => (p === "speaking" ? "idle" : p));
    return result;
  }, []);

  const markIdle = useCallback(() => setPhase((p) => (p === "processing" ? "idle" : p)), []);

  return { phase, interim, setInterim, support, startListening, stopListening, toggle, speak, cancelSpeech, markIdle, sttKind: useServerStt ? "server" : "browser" };
}
