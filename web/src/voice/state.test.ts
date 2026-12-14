import { describe, expect, it } from "vitest";
import type { VoiceAnswer } from "./client";
import { initialState, micLabel, reduce, statusLine, type VoiceState, type VoiceStatus } from "./state";

const ANSWER: VoiceAnswer = {
  spoken: "Visa spent more.",
  text: "Visa spent more [1].",
  abstained: false,
  citations: [],
  suggestions: ["And in 2024?"],
  latency_ms: 10,
  cost_usd: 0,
};
const SUPPORTED = { recognize: true, speak: true };
const idle = () => initialState(SUPPORTED);
const listening = () => reduce(idle(), { type: "tap" });
const thinking = () => reduce(listening(), { type: "final", text: "What drove Visa's costs?" });
const speaking = () => reduce(thinking(), { type: "answer", answer: ANSWER });
const errored = () => reduce(idle(), { type: "fail", kind: "network", message: "offline" });
const unsupported = () => initialState({ recognize: false, speak: true });

const BY_STATUS: Record<VoiceStatus, () => VoiceState> = {
  idle,
  listening,
  thinking,
  speaking,
  error: errored,
  unsupported,
};

describe("voice reducer", () => {
  it("starts idle, or unsupported without recognition", () => {
    expect(idle().status).toBe("idle");
    expect(unsupported().status).toBe("unsupported");
  });

  it("never listens until tapped", () => {
    expect(idle().status).not.toBe("listening");
    expect(listening().status).toBe("listening");
  });

  it("idle -> listening -> thinking -> speaking -> idle", () => {
    let s = reduce(idle(), { type: "tap" });
    expect(s.status).toBe("listening");
    s = reduce(s, { type: "interim", text: "what drove" });
    expect(s.interim).toBe("what drove");
    s = reduce(s, { type: "final", text: "What drove Visa's costs?" });
    expect(s.status).toBe("thinking");
    expect(s.question).toBe("What drove Visa's costs?");
    s = reduce(s, { type: "answer", answer: ANSWER });
    expect(s.status).toBe("speaking");
    expect(s.answer).toBe(ANSWER);
    s = reduce(s, { type: "speechEnd" });
    expect(s.status).toBe("idle");
    expect(s.answer).toBe(ANSWER); // stays on screen
  });

  it("silence with interim text asks it; with nothing goes back to idle", () => {
    const heard = reduce(listening(), { type: "interim", text: "visa revenue" });
    const s = reduce(heard, { type: "silence" });
    expect(s.status).toBe("thinking");
    expect(s.question).toBe("visa revenue");
    expect(reduce(listening(), { type: "silence" }).status).toBe("idle");
  });

  it("an empty final result goes back to idle", () => {
    expect(reduce(listening(), { type: "final", text: "  " }).status).toBe("idle");
  });

  it("tapping the mic while listening stops listening", () => {
    expect(reduce(listening(), { type: "tap" }).status).toBe("idle");
  });

  it("flags a slow answer only while thinking", () => {
    const s = reduce(thinking(), { type: "slow" });
    expect(s.slow).toBe(true);
    expect(reduce(speaking(), { type: "slow" }).slow).toBe(false);
  });

  it("an example chip or typed question asks from idle, error, speaking and unsupported", () => {
    for (const make of [idle, errored, speaking, unsupported]) {
      const s = reduce(make(), { type: "ask", question: "How many employees?" });
      expect(s.status).toBe("thinking");
      expect(s.question).toBe("How many employees?");
    }
  });

  it("ignores too-short questions", () => {
    expect(reduce(idle(), { type: "ask", question: "hi" }).status).toBe("idle");
  });

  it("Stop during listening, thinking and speaking returns to idle", () => {
    for (const make of [listening, thinking, speaking]) {
      expect(reduce(make(), { type: "stop" }).status).toBe("idle");
    }
  });

  it("Stop during thinking drops a late answer", () => {
    const s = reduce(reduce(thinking(), { type: "stop" }), { type: "answer", answer: ANSWER });
    expect(s.status).toBe("idle");
    expect(s.answer).toBeNull();
  });

  it("Stop during speaking keeps the answer on screen", () => {
    expect(reduce(speaking(), { type: "stop" }).answer).toBe(ANSWER);
  });

  it("an error from every state lands in error with its message", () => {
    for (const [name, make] of Object.entries(BY_STATUS)) {
      const s = reduce(make(), { type: "fail", kind: "busy", message: "busy" });
      expect(s.status, name).toBe("error");
      expect(s.error).toEqual({ kind: "busy", message: "busy" });
    }
  });

  it("mic permission denied is an error", () => {
    const s = reduce(listening(), { type: "fail", kind: "mic", message: "Microphone blocked" });
    expect(s.status).toBe("error");
    expect(s.error?.kind).toBe("mic");
  });

  it("recovers from an error by tapping the mic", () => {
    const s = reduce(errored(), { type: "tap" });
    expect(s.status).toBe("listening");
    expect(s.error).toBeNull();
  });

  it("unsupported never moves to listening", () => {
    const events = [
      { type: "tap" },
      { type: "interim", text: "x" },
      { type: "final", text: "visa revenue" },
      { type: "silence" },
    ] as const;
    for (const e of events) expect(reduce(unsupported(), e).status).toBe("unsupported");
    let s = reduce(unsupported(), { type: "ask", question: "visa revenue" });
    expect(s.status).toBe("thinking");
    s = reduce(s, { type: "tap" });
    expect(s.status).toBe("thinking");
    s = reduce(s, { type: "answer", answer: ANSWER });
    s = reduce(s, { type: "speechEnd" });
    expect(s.status).toBe("unsupported");
    s = reduce(reduce(unsupported(), { type: "fail", kind: "network", message: "x" }), { type: "tap" });
    expect(s.status).toBe("error");
  });

  it("Stop returns a text-only session to unsupported", () => {
    const s = reduce(unsupported(), { type: "ask", question: "visa revenue" });
    expect(reduce(s, { type: "stop" }).status).toBe("unsupported");
  });

  it("ignores events that do not apply to the current state", () => {
    expect(reduce(idle(), { type: "answer", answer: ANSWER }).status).toBe("idle");
    expect(reduce(idle(), { type: "speechEnd" }).status).toBe("idle");
    expect(reduce(thinking(), { type: "speechEnd" }).status).toBe("thinking");
    expect(reduce(idle(), { type: "interim", text: "x" }).interim).toBe("");
  });
});

describe("labels", () => {
  it("status line follows the state", () => {
    expect(statusLine(listening())).toBe("Listening…");
    expect(statusLine(thinking())).toBe("Checking the filings…");
    expect(statusLine(speaking())).toBe("Answering…");
    expect(statusLine(idle())).toBe("");
    expect(statusLine(errored())).toBe("offline");
  });

  it("says the slow line while thinking, once flagged", () => {
    expect(statusLine(reduce(thinking(), { type: "slow" }))).toBe("Let me check the filings.");
  });

  it("mic label follows the state", () => {
    expect(micLabel(idle())).toBe("Tap to talk");
    expect(micLabel(listening())).toBe("Listening…");
    expect(micLabel(thinking())).toBe("Checking the filings…");
    expect(micLabel(speaking())).toBe("Answering…");
  });
});
