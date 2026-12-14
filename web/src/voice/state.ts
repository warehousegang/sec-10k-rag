// Pure state machine for voice mode. No React, no browser APIs.

import type { VoiceAnswer } from "./client";
import type { SpeechSupport } from "./speech";

export type VoiceStatus = "idle" | "listening" | "thinking" | "speaking" | "error" | "unsupported";
export type VoiceFailKind = "mic" | "limit" | "busy" | "invalid" | "network";

export interface VoiceState {
  status: VoiceStatus;
  /** No speech recognition: a text box asks instead. Fixed for the session. */
  textOnly: boolean;
  /** Live text while listening. */
  interim: string;
  /** The question being answered, or last answered. */
  question: string;
  answer: VoiceAnswer | null;
  error: { kind: VoiceFailKind; message: string } | null;
  /** The "Let me check the filings." line applies to this question. */
  slow: boolean;
}

export type VoiceEvent =
  | { type: "tap" }
  | { type: "interim"; text: string }
  | { type: "final"; text: string }
  | { type: "silence" }
  | { type: "ask"; question: string }
  | { type: "slow" }
  | { type: "answer"; answer: VoiceAnswer }
  | { type: "fail"; kind: VoiceFailKind; message: string }
  | { type: "speechEnd" }
  | { type: "stop" };

export const MIN_QUESTION = 3;

export function initialState(support: SpeechSupport): VoiceState {
  const textOnly = !support.recognize;
  return {
    status: textOnly ? "unsupported" : "idle",
    textOnly,
    interim: "",
    question: "",
    answer: null,
    error: null,
    slow: false,
  };
}

const home = (s: VoiceState): VoiceStatus => (s.textOnly ? "unsupported" : "idle");

function think(s: VoiceState, question: string): VoiceState {
  const q = question.trim();
  if (q.length < MIN_QUESTION) return { ...s, status: home(s), interim: "" };
  return { ...s, status: "thinking", question: q, interim: "", error: null, slow: false };
}

export function reduce(s: VoiceState, e: VoiceEvent): VoiceState {
  switch (e.type) {
    case "tap":
      if (s.textOnly) return s;
      if (s.status === "listening") return { ...s, status: "idle", interim: "" };
      if (s.status === "idle" || s.status === "error" || s.status === "speaking") {
        return { ...s, status: "listening", interim: "", error: null };
      }
      return s;
    case "interim":
      return s.status === "listening" ? { ...s, interim: e.text } : s;
    case "final":
      return s.status === "listening" ? think(s, e.text) : s;
    case "silence":
      return s.status === "listening" ? think(s, s.interim) : s;
    case "ask":
      return s.status === "thinking" || s.status === "listening" ? s : think(s, e.question);
    case "slow":
      return s.status === "thinking" ? { ...s, slow: true } : s;
    case "answer":
      return s.status === "thinking" ? { ...s, status: "speaking", answer: e.answer, slow: false } : s;
    case "fail":
      return { ...s, status: "error", interim: "", slow: false, error: { kind: e.kind, message: e.message } };
    case "speechEnd":
      return s.status === "speaking" ? { ...s, status: home(s) } : s;
    case "stop":
      if (s.status === "listening" || s.status === "thinking" || s.status === "speaking" || s.status === "error") {
        return { ...s, status: home(s), interim: "", slow: false, error: null };
      }
      return s;
  }
}

export function statusLine(s: VoiceState): string {
  switch (s.status) {
    case "listening":
      return "Listening…";
    case "thinking":
      return s.slow ? "Let me check the filings." : "Checking the filings…";
    case "speaking":
      return "Answering…";
    case "error":
      return s.error?.message ?? "Something went wrong.";
    default:
      return "";
  }
}

export function micLabel(s: VoiceState): string {
  switch (s.status) {
    case "listening":
      return "Listening…";
    case "thinking":
      return "Checking the filings…";
    case "speaking":
      return "Answering…";
    default:
      return "Tap to talk";
  }
}
