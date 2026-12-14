// Voice session controller: listen, ask, speak, stop. No React and no browser globals; everything
// the browser provides is injected so it can be unit-tested with fakes.
import type { VoiceAnswer, VoiceError } from "./client";
import { isVoiceError } from "./client";
import { splitForSpeech } from "./speech";
import { initialState, reduce, type VoiceEvent, type VoiceState } from "./state";

export const SILENCE_MS = 8000;
export const FILLER_MS = 1500;
export const FILLER_TEXT = "Let me check the filings.";
export const MIC_DENIED: VoiceError = {
  kind: "invalid",
  spoken: "I can't use the microphone. Allow it in your browser, or type your question instead.",
};
const NETWORK: VoiceError = {
  kind: "network",
  spoken: "I couldn't reach the server. Check your connection and try again.",
};

export interface Recognizer {
  start(): void;
  stop(): void;
  abort(): void;
  onInterim: (text: string) => void;
  onFinal: (text: string) => void;
  onError: (name: string) => void;
  onEnd: () => void;
}

export interface Speaker {
  speak(chunks: string[], onDone: () => void): void;
  cancel(): void;
}

export interface SessionDeps {
  /** False when the browser has no speech recognition; the session then rests in "unsupported". */
  supported?: boolean;
  recognizer: () => Recognizer;
  speaker: Speaker;
  ask: (question: string, signal: AbortSignal) => Promise<VoiceAnswer | VoiceError>;
  setTimeout: (fn: () => void, ms: number) => unknown;
  clearTimeout: (handle: unknown) => void;
}

export interface Session {
  readonly state: VoiceState;
  start(): void;
  ask(question: string): void;
  stop(): void;
  dispose(): void;
}

export function createSession(deps: SessionDeps, onState: (state: VoiceState) => void): Session {
  let state = initialState(deps.supported ?? true);
  let disposed = false;
  let rec: Recognizer | null = null;
  let controller: AbortController | null = null;
  let silenceTimer: unknown = null;
  let fillerTimer: unknown = null;
  // Bumped whenever in-flight work is cancelled, so late callbacks can tell they are stale.
  let generation = 0;

  const dispatch = (event: VoiceEvent) => {
    const next = reduce(state, event);
    if (next === state) return;
    state = next;
    onState(state);
  };

  const clearTimers = () => {
    if (silenceTimer !== null) deps.clearTimeout(silenceTimer);
    if (fillerTimer !== null) deps.clearTimeout(fillerTimer);
    silenceTimer = fillerTimer = null;
  };

  const releaseRecognizer = (how: "stop" | "abort") => {
    const r = rec;
    rec = null;
    if (r) r[how]();
  };

  // Cancel everything in flight without touching the state.
  const cancelAll = () => {
    generation++;
    clearTimers();
    deps.speaker.cancel();
    controller?.abort();
    controller = null;
    releaseRecognizer("stop");
  };

  const speakThen = (chunks: string[], gen: number, onDone: () => void) => {
    if (chunks.length === 0) return onDone();
    deps.speaker.speak(chunks, () => {
      if (!disposed && gen === generation) onDone();
    });
  };

  const armSilence = (gen: number) => {
    if (silenceTimer !== null) deps.clearTimeout(silenceTimer);
    silenceTimer = deps.setTimeout(() => {
      silenceTimer = null;
      if (disposed || gen !== generation) return;
      generation++;
      releaseRecognizer("abort");
      dispatch({ type: "stop" });
    }, SILENCE_MS);
  };

  const beginAsk = (question: string) => {
    const gen = generation;
    const ctl = new AbortController();
    controller = ctl;
    let fillerSpoken = false;
    fillerTimer = deps.setTimeout(() => {
      fillerTimer = null;
      if (disposed || gen !== generation || fillerSpoken) return;
      fillerSpoken = true;
      deps.speaker.speak([FILLER_TEXT], () => {});
    }, FILLER_MS);

    const settle = (result: VoiceAnswer | VoiceError) => {
      if (disposed || gen !== generation) return;
      if (fillerTimer !== null) deps.clearTimeout(fillerTimer);
      fillerTimer = null;
      controller = null;
      if (fillerSpoken) deps.speaker.cancel();
      if (isVoiceError(result)) {
        dispatch({ type: "error", error: result });
        speakThen(splitForSpeech(result.spoken), gen, () => {});
      } else {
        dispatch({ type: "answer", answer: result });
        speakThen(splitForSpeech(result.spoken), gen, () => dispatch({ type: "spoken" }));
      }
    };
    deps.ask(question, ctl.signal).then(settle, (e) => {
      // An aborted request is a stop; anything else is a network failure.
      if (ctl.signal.aborted || (e as { name?: string } | null)?.name === "AbortError") return;
      settle(NETWORK);
    });
  };

  const startAsk = (event: VoiceEvent, question: string) => {
    const before = state.phase;
    dispatch(event);
    // Only start a request when this dispatch moved us into thinking, never while one is in flight.
    if (before !== "thinking" && state.phase === "thinking") beginAsk(question);
  };

  const fail = (error: VoiceError) => {
    cancelAll();
    dispatch({ type: "error", error });
    speakThen(splitForSpeech(error.spoken), generation, () => {});
  };

  const stop = () => {
    cancelAll();
    dispatch({ type: "stop" });
  };

  return {
    get state() {
      return state;
    },
    start() {
      if (disposed) return;
      dispatch({ type: "start" });
      if (state.phase !== "listening") return;
      const gen = generation;
      const r = deps.recognizer();
      rec = r;
      r.onInterim = (text) => {
        if (disposed || gen !== generation) return;
        armSilence(gen);
        dispatch({ type: "interim", text });
      };
      r.onFinal = (text) => {
        if (disposed || gen !== generation || state.phase !== "listening") return;
        if (silenceTimer !== null) deps.clearTimeout(silenceTimer);
        silenceTimer = null;
        releaseRecognizer("stop");
        startAsk({ type: "final", text }, text);
      };
      r.onError = (name) => {
        if (disposed || gen !== generation) return;
        if (name === "not-allowed" || name === "service-not-allowed") fail(MIC_DENIED);
        else if (name !== "no-speech" && name !== "aborted") fail(NETWORK);
      };
      r.onEnd = () => {
        // The browser ended recognition on its own with nothing to ask.
        if (disposed || gen !== generation || state.phase !== "listening") return;
        stop();
      };
      armSilence(gen);
      r.start();
    },
    ask(question) {
      if (disposed) return;
      const wasListening = state.phase === "listening";
      if (wasListening) stop();
      else if (state.phase === "speaking") cancelAll();
      startAsk({ type: "ask", question }, question);
    },
    stop() {
      if (!disposed) stop();
    },
    dispose() {
      if (disposed) return;
      disposed = true;
      cancelAll();
    },
  };
}
