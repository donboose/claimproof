/**
 * Speech engines behind one interface.
 * - Browser: Web Speech API (keyless fallback; Chrome/Edge).
 * - Server: MediaRecorder -> /api/voice/transcribe and /api/voice/speak (Sarvam AI when SARVAM_API_KEY is set).
 */

export type VoiceLang = "auto" | "en" | "hi";
export type SpeakResult = "spoken" | "no_voice" | "failed" | "cancelled";

export interface ListenCallbacks {
  onInterim: (text: string) => void;
  onFinal: (text: string, language: string | null) => void;
  onError: (code: string, message: string) => void;
  onEnd: () => void;
}

export interface SttEngine {
  kind: "browser" | "server";
  start(lang: VoiceLang, cb: ListenCallbacks): void;
  stop(): void;
  abort(): void;
}

export interface TtsEngine {
  kind: "browser" | "server";
  speak(text: string, bcp47: string): Promise<SpeakResult>;
  cancel(): void;
}

// ---- minimal Web Speech typings (not in TypeScript's lib.dom) ----
interface SRAlternative { transcript: string }
interface SRResult { isFinal: boolean; 0: SRAlternative; length: number }
interface SREvent { resultIndex: number; results: { length: number; [i: number]: SRResult } }
interface SRErrorEvent { error: string; message?: string }
interface SpeechRecognitionLike {
  lang: string;
  interimResults: boolean;
  continuous: boolean;
  maxAlternatives: number;
  onresult: ((e: SREvent) => void) | null;
  onerror: ((e: SRErrorEvent) => void) | null;
  onend: (() => void) | null;
  start(): void;
  stop(): void;
  abort(): void;
}
type SRCtor = new () => SpeechRecognitionLike;

export function browserSttCtor(): SRCtor | null {
  const w = window as unknown as { SpeechRecognition?: SRCtor; webkitSpeechRecognition?: SRCtor };
  return w.SpeechRecognition ?? w.webkitSpeechRecognition ?? null;
}

export function isBrave(): boolean {
  return Boolean((navigator as unknown as { brave?: unknown }).brave);
}

export const bcp47For = (lang: VoiceLang): string => (lang === "hi" ? "hi-IN" : "en-IN");

export class BrowserStt implements SttEngine {
  kind = "browser" as const;
  private rec: SpeechRecognitionLike | null = null;

  start(lang: VoiceLang, cb: ListenCallbacks): void {
    const Ctor = browserSttCtor();
    if (!Ctor) {
      cb.onError("unsupported", "Voice needs Chrome or Edge, or type below.");
      cb.onEnd();
      return;
    }
    const rec = new Ctor();
    rec.lang = bcp47For(lang);
    rec.interimResults = true;
    rec.continuous = false;
    rec.maxAlternatives = 1;
    let finalText = "";
    rec.onresult = (e) => {
      let interim = "";
      for (let i = e.resultIndex; i < e.results.length; i++) {
        const r = e.results[i];
        if (r.isFinal) finalText += r[0].transcript;
        else interim += r[0].transcript;
      }
      cb.onInterim((finalText + " " + interim).trim());
    };
    rec.onerror = (e) => cb.onError(e.error, e.message || e.error);
    rec.onend = () => {
      this.rec = null;
      if (finalText.trim()) cb.onFinal(finalText.trim(), rec.lang);
      cb.onEnd();
    };
    this.rec = rec;
    rec.start();
  }

  stop(): void {
    this.rec?.stop();
  }

  abort(): void {
    this.rec?.abort();
    this.rec = null;
  }
}

/** Speech detection for paid server STT: only clips that contain speech are uploaded, and recording ends soon after the speaker stops. */
const VAD = { rms: 0.015, endSilenceMs: 1800, noSpeechMs: 8000, minClipMs: 600, maxClipMs: 30000 };

export class ServerStt implements SttEngine {
  kind = "server" as const;
  private recorder: MediaRecorder | null = null;
  private stream: MediaStream | null = null;
  private aborted = false;
  private timer: number | null = null;
  private vadTimer: number | null = null;
  private audioCtx: AudioContext | null = null;
  private heardSpeech = false;
  private startedAt = 0;

  /** Watch the mic level: stop after trailing silence, or give up if nobody speaks. */
  private watchLevel(stream: MediaStream): void {
    this.heardSpeech = false;
    this.startedAt = performance.now();
    try {
      this.audioCtx = new AudioContext();
      const analyser = this.audioCtx.createAnalyser();
      analyser.fftSize = 1024;
      this.audioCtx.createMediaStreamSource(stream).connect(analyser);
      const buf = new Float32Array(analyser.fftSize);
      let lastLoud = this.startedAt;
      this.vadTimer = window.setInterval(() => {
        analyser.getFloatTimeDomainData(buf);
        let sum = 0;
        for (const v of buf) sum += v * v;
        const now = performance.now();
        if (Math.sqrt(sum / buf.length) > VAD.rms) {
          this.heardSpeech = true;
          lastLoud = now;
        }
        if (this.heardSpeech ? now - lastLoud > VAD.endSilenceMs : now - this.startedAt > VAD.noSpeechMs) this.stop();
      }, 100);
    } catch {
      this.heardSpeech = true; // no level meter available: fall back to uploading what was recorded
    }
  }

  start(lang: VoiceLang, cb: ListenCallbacks): void {
    this.aborted = false;
    if (!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === "undefined") {
      cb.onError("unsupported", "This browser can't record audio.");
      cb.onEnd();
      return;
    }
    navigator.mediaDevices
      .getUserMedia({ audio: true })
      .then((stream) => {
        this.stream = stream;
        const mime = ["audio/webm;codecs=opus", "audio/webm", "audio/ogg;codecs=opus", "audio/mp4"].find((m) => MediaRecorder.isTypeSupported(m)) ?? "";
        const recorder = new MediaRecorder(stream, mime ? { mimeType: mime } : undefined);
        const chunks: Blob[] = [];
        recorder.ondataavailable = (e) => e.data.size && chunks.push(e.data);
        recorder.onstop = async () => {
          const durationMs = performance.now() - this.startedAt;
          const heard = this.heardSpeech;
          this.cleanup();
          if (this.aborted || !chunks.length) {
            cb.onEnd();
            return;
          }
          if (!heard || durationMs < VAD.minClipMs) {
            // Nothing worth paying to transcribe.
            cb.onError("no-speech", "I didn't hear anything, so nothing was sent.");
            cb.onEnd();
            return;
          }
          cb.onInterim("Transcribing…");
          try {
            const form = new FormData();
            form.append("file", new Blob(chunks, { type: recorder.mimeType || "audio/webm" }), "speech.webm");
            form.append("language", lang);
            const res = await fetch("/api/voice/transcribe", { method: "POST", body: form });
            if (!res.ok) throw new Error(`transcribe ${res.status}`);
            const body = (await res.json()) as { transcript: string; language: string | null };
            if (body.transcript?.trim()) cb.onFinal(body.transcript.trim(), body.language);
            else cb.onError("no-speech", "I didn't hear anything.");
          } catch {
            cb.onError("server_failed", "Server speech-to-text failed.");
          }
          cb.onEnd();
        };
        this.recorder = recorder;
        recorder.start();
        this.watchLevel(stream);
        cb.onInterim("Listening… (tap again or release space to send)");
        this.timer = window.setTimeout(() => this.stop(), VAD.maxClipMs);
      })
      .catch((err: DOMException) => {
        cb.onError(err.name === "NotAllowedError" ? "not-allowed" : "audio-capture", err.message);
        cb.onEnd();
      });
  }

  private cleanup(): void {
    if (this.timer) window.clearTimeout(this.timer);
    if (this.vadTimer) window.clearInterval(this.vadTimer);
    this.vadTimer = null;
    void this.audioCtx?.close().catch(() => undefined);
    this.audioCtx = null;
    this.stream?.getTracks().forEach((t) => t.stop());
    this.stream = null;
    this.recorder = null;
  }

  stop(): void {
    if (this.recorder?.state === "recording") this.recorder.stop();
  }

  abort(): void {
    this.aborted = true;
    this.stop();
  }
}

function splitSentences(text: string): string[] {
  const parts = text.match(/[^.!?।]+[.!?।]*\s*/g) ?? [text];
  const out: string[] = [];
  for (const p of parts) {
    const last = out[out.length - 1];
    if (last && (last + p).length < 180) out[out.length - 1] = last + p;
    else out.push(p);
  }
  return out.map((s) => s.trim()).filter(Boolean);
}

export function pickVoice(bcp47: string): SpeechSynthesisVoice | null {
  if (!("speechSynthesis" in window)) return null;
  const voices = window.speechSynthesis.getVoices();
  const lc = bcp47.toLowerCase();
  const base = lc.split("-")[0];
  return (
    voices.find((v) => v.lang.toLowerCase().replace("_", "-") === lc) ??
    (base === "en" ? voices.find((v) => v.lang.toLowerCase().startsWith("en")) : voices.find((v) => v.lang.toLowerCase().startsWith(base))) ??
    null
  );
}

export class BrowserTts implements TtsEngine {
  kind = "browser" as const;
  private cancelled = false;

  speak(text: string, bcp47: string): Promise<SpeakResult> {
    if (!("speechSynthesis" in window)) return Promise.resolve("no_voice");
    const synth = window.speechSynthesis;
    synth.cancel();
    this.cancelled = false;
    const voice = pickVoice(bcp47);
    if (!voice && bcp47.startsWith("hi")) return Promise.resolve("no_voice");
    const chunks = splitSentences(text);
    return new Promise((resolve) => {
      let i = 0;
      const next = () => {
        if (this.cancelled) return resolve("cancelled");
        if (i >= chunks.length) return resolve("spoken");
        const u = new SpeechSynthesisUtterance(chunks[i++]);
        u.lang = voice?.lang ?? bcp47;
        if (voice) u.voice = voice;
        u.rate = 1.03;
        u.onend = next;
        u.onerror = (e) => resolve(e.error === "interrupted" || e.error === "canceled" ? "cancelled" : "failed");
        synth.speak(u);
      };
      next();
    });
  }

  cancel(): void {
    this.cancelled = true;
    if ("speechSynthesis" in window) window.speechSynthesis.cancel();
  }
}

export class ServerTts implements TtsEngine {
  kind = "server" as const;
  private audio: HTMLAudioElement | null = null;
  private resolveCurrent: ((r: SpeakResult) => void) | null = null;

  async speak(text: string, bcp47: string): Promise<SpeakResult> {
    this.cancel();
    let res: Response;
    try {
      res = await fetch("/api/voice/speak", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ text, language: bcp47 }) });
    } catch {
      return "failed";
    }
    if (!res.ok) return "failed";
    const url = URL.createObjectURL(await res.blob());
    return new Promise((resolve) => {
      const audio = new Audio(url);
      this.audio = audio;
      this.resolveCurrent = resolve;
      const done = (r: SpeakResult) => {
        URL.revokeObjectURL(url);
        this.audio = null;
        this.resolveCurrent = null;
        resolve(r);
      };
      audio.onended = () => done("spoken");
      audio.onerror = () => done("failed");
      audio.play().catch(() => done("failed"));
    });
  }

  cancel(): void {
    if (this.audio) {
      this.audio.pause();
      this.audio = null;
    }
    this.resolveCurrent?.("cancelled");
    this.resolveCurrent = null;
  }
}
