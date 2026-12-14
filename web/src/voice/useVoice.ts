import { useEffect, useRef, useState } from "react";
import { askVoice } from "./client";
import { createSession, type Recognizer, type Session, type Speaker } from "./session";
import { pickVoice, speechSupport } from "./speech";
import type { VoiceState } from "./state";

type RecognitionCtor = new () => {
  lang: string;
  interimResults: boolean;
  continuous: boolean;
  onresult: ((e: any) => void) | null;
  onerror: ((e: { error: string }) => void) | null;
  onend: (() => void) | null;
  start(): void;
  stop(): void;
  abort(): void;
};

function browserRecognizer(): Recognizer {
  const w = window as unknown as { SpeechRecognition?: RecognitionCtor; webkitSpeechRecognition?: RecognitionCtor };
  const Ctor = (w.SpeechRecognition ?? w.webkitSpeechRecognition) as RecognitionCtor;
  const native = new Ctor();
  native.lang = "en-US";
  native.interimResults = true;
  native.continuous = false;
  const r: Recognizer = {
    start: () => native.start(),
    stop: () => native.stop(),
    abort: () => native.abort(),
    onInterim: () => {},
    onFinal: () => {},
    onError: () => {},
    onEnd: () => {},
  };
  native.onresult = (e) => {
    for (let i = e.resultIndex; i < e.results.length; i++) {
      const res = e.results[i];
      const text = String(res[0]?.transcript ?? "").trim();
      if (res.isFinal) r.onFinal(text);
      else r.onInterim(text);
    }
  };
  native.onerror = (e) => r.onError(e.error);
  native.onend = () => r.onEnd();
  return r;
}

function browserSpeaker(): Speaker {
  let token = 0;
  return {
    speak(chunks, onDone) {
      const synth = window.speechSynthesis;
      const my = ++token;
      const voice = pickVoice(synth.getVoices());
      const next = (i: number) => {
        if (my !== token) return;
        if (i >= chunks.length) return onDone();
        const u = new SpeechSynthesisUtterance(chunks[i]);
        u.lang = "en-US";
        if (voice) u.voice = voice;
        u.onend = () => next(i + 1);
        u.onerror = () => next(i + 1);
        synth.speak(u);
      };
      next(0);
    },
    cancel() {
      token++;
      window.speechSynthesis.cancel();
    },
  };
}

export interface VoiceControls {
  start(): void;
  ask(question: string): void;
  stop(): void;
}

export function useVoice(): [VoiceState, VoiceControls] {
  const sessionRef = useRef<Session | null>(null);
  const [state, setState] = useState<VoiceState>(() => {
    const session = createSession(
      {
        supported: speechSupport().recognize,
        recognizer: browserRecognizer,
        speaker: browserSpeaker(),
        ask: askVoice,
        setTimeout: (fn, ms) => window.setTimeout(fn, ms),
        clearTimeout: (h) => window.clearTimeout(h as number),
      },
      (s) => setState(s),
    );
    sessionRef.current = session;
    return session.state;
  });
  useEffect(() => {
    return () => sessionRef.current?.dispose();
  }, []);
  const controls = useRef<VoiceControls>({
    start: () => sessionRef.current?.start(),
    ask: (q) => sessionRef.current?.ask(q),
    stop: () => sessionRef.current?.stop(),
  });
  return [state, controls.current];
}
