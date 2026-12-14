import { useCallback, useEffect, useMemo, useReducer, useRef } from "react";
import { askVoice, isVoiceError } from "./client";
import { pickVoice, speechSupport, splitForSpeech } from "./speech";
import { initialState, MIN_QUESTION, reduce, type VoiceFailKind } from "./state";

export const SILENCE_MS = 8000;
export const SLOW_MS = 1500;
const SLOW_LINE = "Let me check the filings.";

interface Recognition {
  lang: string;
  interimResults: boolean;
  continuous: boolean;
  onresult: ((e: RecognitionEvent) => void) | null;
  onerror: ((e: { error: string }) => void) | null;
  onend: (() => void) | null;
  start(): void;
  stop(): void;
  abort(): void;
}
interface RecognitionEvent {
  resultIndex: number;
  results: ArrayLike<ArrayLike<{ transcript: string }> & { isFinal: boolean }>;
}
type RecognitionCtor = new () => Recognition;

function recognitionCtor(): RecognitionCtor | undefined {
  const w = window as unknown as { SpeechRecognition?: RecognitionCtor; webkitSpeechRecognition?: RecognitionCtor };
  return w.SpeechRecognition ?? w.webkitSpeechRecognition;
}

export function useVoice() {
  const support = useMemo(() => speechSupport(), []);
  const [state, dispatch] = useReducer(reduce, support, initialState);
  const stateRef = useRef(state);
  stateRef.current = state;

  const rec = useRef<Recognition | null>(null);
  const silenceTimer = useRef<number | undefined>(undefined);
  const slowTimer = useRef<number | undefined>(undefined);
  const abort = useRef<AbortController | null>(null);
  const speechToken = useRef(0);

  const cancelSpeech = useCallback(() => {
    speechToken.current++;
    if (support.speak) window.speechSynthesis.cancel();
  }, [support.speak]);

  const speak = useCallback(
    (text: string, onDone?: () => void) => {
      cancelSpeech();
      const chunks = support.speak ? splitForSpeech(text) : [];
      if (!chunks.length) {
        onDone?.();
        return;
      }
      const token = speechToken.current;
      const voice = pickVoice(window.speechSynthesis.getVoices());
      chunks.forEach((chunk, i) => {
        const u = new SpeechSynthesisUtterance(chunk);
        if (voice) {
          u.voice = voice;
          u.lang = voice.lang;
        } else u.lang = "en-US";
        const last = i === chunks.length - 1;
        const done = () => {
          if (token === speechToken.current && last) onDone?.();
        };
        u.onend = done;
        u.onerror = done;
        window.speechSynthesis.speak(u);
      });
    },
    [cancelSpeech, support.speak],
  );

  const clearTimers = useCallback(() => {
    window.clearTimeout(silenceTimer.current);
    window.clearTimeout(slowTimer.current);
  }, []);

  const stopRecognition = useCallback(() => {
    window.clearTimeout(silenceTimer.current);
    const r = rec.current;
    rec.current = null;
    if (r) {
      r.onresult = r.onerror = r.onend = null;
      try {
        r.abort();
      } catch {
        /* already stopped */
      }
    }
  }, []);

  const stop = useCallback(() => {
    abort.current?.abort();
    abort.current = null;
    clearTimers();
    stopRecognition();
    cancelSpeech();
    dispatch({ type: "stop" });
  }, [cancelSpeech, clearTimers, stopRecognition]);

  const fail = useCallback(
    (kind: VoiceFailKind, message: string, spoken?: string) => {
      clearTimers();
      stopRecognition();
      dispatch({ type: "fail", kind, message });
      if (spoken && support.speak) speak(spoken);
    },
    [clearTimers, speak, stopRecognition, support.speak],
  );

  const run = useCallback(
    async (question: string) => {
      const q = question.trim();
      abort.current?.abort();
      const ctl = new AbortController();
      abort.current = ctl;
      slowTimer.current = window.setTimeout(() => {
        dispatch({ type: "slow" });
        if (support.speak) speak(SLOW_LINE);
      }, SLOW_MS);
      try {
        const r = await askVoice(q, ctl.signal);
        window.clearTimeout(slowTimer.current);
        if (ctl.signal.aborted) return;
        if (isVoiceError(r)) {
          fail(r.kind, r.spoken, r.spoken);
          return;
        }
        dispatch({ type: "answer", answer: r });
        if (support.speak) speak(r.spoken, () => dispatch({ type: "speechEnd" }));
        else dispatch({ type: "speechEnd" });
      } catch {
        window.clearTimeout(slowTimer.current);
        // Aborted: Stop already moved the state.
      }
    },
    [fail, speak, support.speak],
  );

  const ask = useCallback(
    (question: string) => {
      const s = stateRef.current.status;
      if (question.trim().length < MIN_QUESTION || s === "thinking" || s === "listening") return;
      cancelSpeech();
      dispatch({ type: "ask", question });
      void run(question);
    },
    [cancelSpeech, run],
  );

  const finish = useCallback(
    (type: "final" | "silence", text: string) => {
      stopRecognition();
      if (text.trim().length < MIN_QUESTION) {
        dispatch({ type: "silence" });
        return;
      }
      dispatch({ type, text } as { type: "final"; text: string });
      void run(text);
    },
    [run, stopRecognition],
  );

  /** The only place the microphone starts, and only from a tap. */
  const tap = useCallback(() => {
    const s = stateRef.current;
    if (s.textOnly || s.status === "thinking") return;
    if (s.status === "listening") {
      stopRecognition();
      dispatch({ type: "tap" });
      return;
    }
    const Ctor = recognitionCtor();
    if (!Ctor) return;
    cancelSpeech();
    abort.current?.abort();
    const r = new Ctor();
    r.lang = "en-US";
    r.interimResults = true;
    r.continuous = false;
    let heard = "";
    const armSilence = () => {
      window.clearTimeout(silenceTimer.current);
      silenceTimer.current = window.setTimeout(() => finish("silence", heard), SILENCE_MS);
    };
    r.onresult = (e) => {
      let text = "";
      let isFinal = false;
      for (let i = 0; i < e.results.length; i++) {
        text += e.results[i][0].transcript;
        if (e.results[i].isFinal) isFinal = true;
      }
      heard = text;
      if (isFinal) finish("final", text);
      else {
        dispatch({ type: "interim", text });
        armSilence();
      }
    };
    r.onerror = (e) => {
      if (e.error === "not-allowed" || e.error === "service-not-allowed") {
        fail("mic", "Microphone access is blocked. Allow it in your browser, or type your question instead.");
      } else if (e.error === "no-speech") finish("silence", heard);
      else if (e.error !== "aborted") fail("network", "Speech recognition failed. Try again, or type instead.");
    };
    r.onend = () => {
      if (rec.current === r) finish("silence", heard);
    };
    rec.current = r;
    dispatch({ type: "tap" });
    armSilence();
    try {
      r.start();
    } catch {
      fail("mic", "Couldn't start the microphone. Try again, or type your question instead.");
    }
  }, [cancelSpeech, fail, finish, stopRecognition]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape" && stateRef.current.status !== "idle" && stateRef.current.status !== "unsupported") stop();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [stop]);

  // Leaving voice mode turns everything off.
  useEffect(
    () => () => {
      abort.current?.abort();
      window.clearTimeout(silenceTimer.current);
      window.clearTimeout(slowTimer.current);
      speechToken.current++;
      if (typeof window !== "undefined" && window.speechSynthesis) window.speechSynthesis.cancel();
      const r = rec.current;
      if (r) {
        r.onresult = r.onerror = r.onend = null;
        r.abort();
      }
    },
    [],
  );

  return { state, support, tap, ask, stop };
}
