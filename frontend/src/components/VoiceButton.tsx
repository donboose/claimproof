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
  size?: "lg" | "md";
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
    const isTyping = (t: EventTarget | null) => t instanceof HTMLElement && (t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.isContentEditable);
    const down = (e: KeyboardEvent) => {
      if (e.code !== "Space" || e.repeat || isTyping(e.target)) return;
      e.preventDefault();
      held.current = true;
      if (phaseRef.current !== "listening") onStart();
    };
    const up = (e: KeyboardEvent) => {
      if (e.code !== "Space" || !held.current) return;
      e.preventDefault();
      held.current = false;
      if (phaseRef.current === "listening") onStop();
    };
    window.addEventListener("keydown", down);
    window.addEventListener("keyup", up);
    return () => {
      window.removeEventListener("keydown", down);
      window.removeEventListener("keyup", up);
    };
  }, [spacebar, disabled, onStart, onStop]);

  const click = () => {
    if (phase === "listening") onStop();
    else if (phase === "speaking") {
      onBargeIn();
      onStart();
    } else if (phase === "idle") onStart();
  };

  const dim = size === "lg" ? "h-28 w-28" : "h-20 w-20";
  return (
    <div className="flex flex-col items-center gap-3">
      <div className="relative">
        {phase === "listening" && <span className={cx("absolute inset-0 animate-ping rounded-full bg-rose-400/30", dim)} />}
        <button
          type="button"
          onClick={click}
          disabled={disabled || phase === "processing"}
          aria-label={LABEL[phase]}
          className={cx(
            "relative flex items-center justify-center rounded-full shadow-lg transition-all focus-visible:outline-4 focus-visible:outline-offset-4 focus-visible:outline-teal-300 disabled:cursor-not-allowed",
            dim,
            phase === "listening" ? "bg-rose-600 text-white scale-105" : phase === "speaking" ? "bg-teal-50 text-teal-700 ring-2 ring-teal-600" : "bg-teal-700 text-white hover:bg-teal-800",
            disabled && "bg-slate-300 hover:bg-slate-300",
          )}
        >
          {phase === "listening" ? <StopIcon size={size === "lg" ? 40 : 30} /> : phase === "processing" ? <Spinner className="h-8 w-8" /> : phase === "speaking" ? <SpeakerIcon size={size === "lg" ? 42 : 32} /> : <MicIcon size={size === "lg" ? 44 : 34} />}
        </button>
      </div>
      <p className="text-sm font-medium text-slate-600">{LABEL[phase]}</p>
      {spacebar && !disabled && <p className="-mt-2 text-xs text-slate-400">or hold <kbd className="rounded border border-slate-300 bg-white px-1 font-sans">Space</kbd> to talk</p>}
    </div>
  );
}
