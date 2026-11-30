import { useEffect, useRef } from "react";
import type { VoicePhase } from "../voice/useVoice";
import { MicIcon, SpeakerIcon, StopIcon } from "./icons";
import { Spinner, cx } from "./ui";

interface Props {
  phase: VoicePhase;
  disabled?: boolean;
  onStart: () => void;
  onStop: () => void;
  onBargeIn: () => void;
  size?: "lg" | "md" | "sm";
  spacebar?: boolean;
}

const LABEL: Record<VoicePhase, string> = {
  idle: "Tap to speak",
  listening: "Listening… tap to send",
  processing: "Thinking…",
  speaking: "Speaking — tap to interrupt",
};

/** Large tap-to-toggle mic. Hold the spacebar for push-to-talk (released = send). */
export function VoiceButton({ phase, disabled, onStart, onStop, onBargeIn, size = "lg", spacebar = true }: Props) {
  const held = useRef(false);
  const phaseRef = useRef(phase);
  phaseRef.current = phase;

  useEffect(() => {
    if (!spacebar || disabled) return;
    const NON_TEXT_INPUTS = new Set(["button", "checkbox", "radio", "range", "color", "file", "submit", "reset", "image"]);
    // Only real text entry keeps the spacebar; everywhere else Space means push-to-talk.
    const isTyping = (t: EventTarget | null) =>
      t instanceof HTMLElement && (t.tagName === "TEXTAREA" || t.isContentEditable || (t instanceof HTMLInputElement && !NON_TEXT_INPUTS.has(t.type)));
    // Capture phase, before the focused element sees the key: a clicked button would otherwise be pressed, a select opened, a scroll area scrolled (on every auto-repeat).
    const down = (e: KeyboardEvent) => {
      if (e.code !== "Space" || isTyping(e.target)) return;
      e.preventDefault();
      e.stopPropagation();
      if (e.repeat || held.current) return;
      const focused = document.activeElement;
      if (focused instanceof HTMLElement && focused !== document.body) focused.blur();
      held.current = true;
      if (phaseRef.current !== "listening") onStart();
    };
    const up = (e: KeyboardEvent) => {
      if (e.code !== "Space" || !held.current) return;
      e.preventDefault();
      e.stopPropagation();
      held.current = false;
      if (phaseRef.current === "listening") onStop();
    };
    const press = (e: KeyboardEvent) => {
      if (e.code === "Space" && !isTyping(e.target)) e.preventDefault();
    };
    window.addEventListener("keydown", down, true);
    window.addEventListener("keyup", up, true);
    window.addEventListener("keypress", press, true);
    return () => {
      window.removeEventListener("keydown", down, true);
      window.removeEventListener("keyup", up, true);
      window.removeEventListener("keypress", press, true);
    };
  }, [spacebar, disabled, onStart, onStop]);

  const click = () => {
    if (phase === "listening") onStop();
    else if (phase === "speaking") {
      onBargeIn();
      onStart();
    } else if (phase === "idle") onStart();
  };

  const dim = size === "lg" ? 112 : size === "md" ? 84 : 52;
  const tone = phase === "listening" ? "from-rose-500 via-fuchsia-500 to-orange-400" : phase === "speaking" ? "from-teal-400 via-cyan-400 to-indigo-500" : phase === "processing" ? "from-indigo-500 via-violet-500 to-teal-400" : "from-teal-500 via-cyan-500 to-indigo-500";
  const icon = size === "sm" ? 20 : size === "md" ? 30 : 38;
  return (
    <div className="flex flex-col items-center gap-2.5">
      <div className="relative flex items-center justify-center" style={{ width: dim * 1.35, height: dim * 1.35 }}>
        {(phase === "listening" || phase === "speaking") && (
          <>
            <span className={cx("absolute rounded-full animate-ring-out", phase === "listening" ? "bg-rose-500/25" : "bg-teal-400/20")} style={{ width: dim, height: dim }} />
            <span className={cx("absolute rounded-full animate-ring-out [animation-delay:0.6s]", phase === "listening" ? "bg-fuchsia-500/20" : "bg-indigo-400/20")} style={{ width: dim, height: dim }} />
          </>
        )}
        <span className={cx("absolute rounded-full bg-gradient-to-tr opacity-60 blur-xl", tone, phase === "idle" ? "animate-orb-pulse" : "")} style={{ width: dim * 0.95, height: dim * 0.95 }} />
        <span className={cx("absolute rounded-full bg-[conic-gradient(from_0deg,rgba(45,212,191,0.9),rgba(124,92,255,0.9),rgba(244,63,94,0.6),rgba(45,212,191,0.9))] p-[2px]", phase === "processing" ? "animate-orb-spin" : "animate-[orb-spin_14s_linear_infinite]")} style={{ width: dim + 6, height: dim + 6 }}>
          <span className="block h-full w-full rounded-full bg-panel" />
        </span>
        <button
          type="button"
          onClick={click}
          disabled={disabled || phase === "processing"}
          aria-label={LABEL[phase]}
          className={cx(
            "relative flex items-center justify-center rounded-full bg-gradient-to-br text-white shadow-[inset_0_1px_0_rgba(255,255,255,0.35),0_10px_30px_-8px_rgba(20,184,166,0.6)] transition-transform focus-visible:outline-4 focus-visible:outline-offset-4 focus-visible:outline-teal-300 disabled:cursor-not-allowed",
            tone,
            phase === "listening" && "scale-105",
            disabled && "grayscale",
          )}
          style={{ width: dim, height: dim }}
        >
          {phase === "listening" ? <StopIcon size={icon} /> : phase === "processing" ? <Spinner className="h-7 w-7 border-[3px]" /> : phase === "speaking" ? <SpeakerIcon size={icon} /> : <MicIcon size={icon} />}
        </button>
      </div>
      {size !== "sm" && (
        <div className="text-center">
          <p className={cx("text-sm font-medium", phase === "processing" ? "shimmer-text" : phase === "listening" ? "text-rose-600" : "text-slate-700")}>{LABEL[phase]}</p>
          {spacebar && !disabled && <p className="mt-0.5 text-[11px] text-slate-500">or hold <kbd className="rounded border border-slate-300 bg-slate-50 px-1 font-sans text-slate-400">Space</kbd> to talk</p>}
        </div>
      )}
    </div>
  );
}
