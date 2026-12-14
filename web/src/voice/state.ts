import type { VoiceAnswer, VoiceError } from "./client";

export type Phase = "idle" | "listening" | "thinking" | "speaking" | "error" | "unsupported";

export type VoiceState = {
  phase: Phase;
  transcript: string;
  question: string;
  answer: VoiceAnswer | null;
  error: VoiceError | null;
};

export type VoiceEvent =
  | { type: "start" }
  | { type: "interim"; text: string }
  | { type: "final"; text: string }
  | { type: "ask"; question: string }
  | { type: "answer"; answer: VoiceAnswer }
  | { type: "error"; error: VoiceError }
  | { type: "spoken" }
  | { type: "stop" };

export function initialState(supported: boolean): VoiceState {
  return {
    phase: supported ? "idle" : "unsupported",
    transcript: "",
    question: "",
    answer: null,
    error: null,
  };
}

export function reduce(state: VoiceState, event: VoiceEvent): VoiceState {
  const { phase } = state;
  switch (event.type) {
    case "start":
      if (phase === "idle" || phase === "error") {
        return { ...state, phase: "listening", transcript: "", answer: null, error: null };
      }
      return state;
    case "interim":
      return phase === "listening" ? { ...state, transcript: event.text } : state;
    case "final":
      return phase === "listening"
        ? { ...state, phase: "thinking", question: event.text }
        : state;
    case "ask":
      if (
        phase === "idle" ||
        phase === "error" ||
        phase === "speaking" ||
        phase === "unsupported"
      ) {
        return { ...state, phase: "thinking", question: event.question, answer: null, error: null };
      }
      return state;
    case "answer":
      return phase === "thinking" ? { ...state, phase: "speaking", answer: event.answer } : state;
    case "spoken":
      return phase === "speaking" ? { ...state, phase: "idle" } : state;
    case "error":
      return phase === "unsupported"
        ? { ...state, error: event.error }
        : { ...state, phase: "error", error: event.error };
    case "stop":
      return phase === "listening" || phase === "thinking" || phase === "speaking"
        ? { ...state, phase: "idle" }
        : state;
    default:
      return state;
  }
}

export function statusText(state: VoiceState): string {
  switch (state.phase) {
    case "idle":
      return "Tap the mic and ask about a company's 10-K.";
    case "listening":
      return "Listening…";
    case "thinking":
      return "Checking the filings…";
    case "speaking":
      return "Answering…";
    case "error":
      return state.error?.spoken ?? "";
    case "unsupported":
      return "Voice input works best in Chrome or Safari. Type your question instead.";
  }
}

export function micLabel(state: VoiceState): "Ask" | "Stop" {
  return state.phase === "idle" || state.phase === "error" ? "Ask" : "Stop";
}
