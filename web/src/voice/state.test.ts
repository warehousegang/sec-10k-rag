import { describe, expect, it } from "vitest";
import type { VoiceAnswer, VoiceError } from "./client";
import { initialState, micLabel, reduce, statusText, type Phase, type VoiceState } from "./state";

const answer: VoiceAnswer = {
  spoken: "Apple earned a lot.",
  text: "Apple earned a lot.",
  abstained: false,
  citations: [],
  suggestions: [],
  latency_ms: 1,
  cost_usd: 0,
};
const err: VoiceError = { kind: "busy", spoken: "I'm busy right now." };

function at(phase: Phase, extra: Partial<VoiceState> = {}): VoiceState {
  return { ...initialState(true), phase, ...extra };
}

describe("initialState", () => {
  it("starts idle when supported", () => {
    expect(initialState(true)).toEqual({
      phase: "idle",
      transcript: "",
      question: "",
      answer: null,
      error: null,
    });
  });
  it("starts unsupported when speech recognition is missing", () => {
    expect(initialState(false).phase).toBe("unsupported");
  });
});

describe("start", () => {
  it("idle -> listening, clearing transcript, answer and error", () => {
    const s = reduce(at("idle", { transcript: "x", answer, error: err }), { type: "start" });
    expect(s.phase).toBe("listening");
    expect(s.transcript).toBe("");
    expect(s.answer).toBeNull();
    expect(s.error).toBeNull();
  });
  it("error -> listening", () => {
    expect(reduce(at("error", { error: err }), { type: "start" })).toMatchObject({
      phase: "listening",
      error: null,
    });
  });
  it("is ignored in unsupported", () => {
    const s = initialState(false);
    expect(reduce(s, { type: "start" })).toBe(s);
  });
  it.each(["listening", "thinking", "speaking"] as Phase[])("is ignored in %s", (p) => {
    const s = at(p);
    expect(reduce(s, { type: "start" })).toBe(s);
  });
});

describe("interim and final", () => {
  it("interim updates transcript while listening", () => {
    expect(reduce(at("listening"), { type: "interim", text: "app" }).transcript).toBe("app");
  });
  it("interim is ignored outside listening", () => {
    const s = at("thinking");
    expect(reduce(s, { type: "interim", text: "x" })).toBe(s);
  });
  it("final -> thinking with the question", () => {
    expect(reduce(at("listening"), { type: "final", text: "What is Apple's revenue?" })).toMatchObject({
      phase: "thinking",
      question: "What is Apple's revenue?",
    });
  });
  it("final is ignored outside listening", () => {
    const s = at("idle");
    expect(reduce(s, { type: "final", text: "x" })).toBe(s);
  });
});

describe("ask", () => {
  it.each(["idle", "error", "speaking", "unsupported"] as Phase[])("%s -> thinking", (p) => {
    const s = reduce(at(p, { answer, error: err }), { type: "ask", question: "Q?" });
    expect(s).toMatchObject({ phase: "thinking", question: "Q?", answer: null, error: null });
  });
  it.each(["listening", "thinking"] as Phase[])("is ignored in %s", (p) => {
    const s = at(p);
    expect(reduce(s, { type: "ask", question: "Q" })).toBe(s);
  });
});

describe("answer and spoken", () => {
  it("answer -> speaking while thinking", () => {
    expect(reduce(at("thinking"), { type: "answer", answer })).toMatchObject({
      phase: "speaking",
      answer,
    });
  });
  it("answer is ignored when not thinking", () => {
    const s = at("idle");
    expect(reduce(s, { type: "answer", answer })).toBe(s);
  });
  it("spoken -> idle while speaking", () => {
    expect(reduce(at("speaking", { answer }), { type: "spoken" }).phase).toBe("idle");
  });
  it("spoken is ignored when not speaking", () => {
    const s = at("thinking");
    expect(reduce(s, { type: "spoken" })).toBe(s);
  });
});

describe("error", () => {
  it.each(["idle", "listening", "thinking", "speaking", "error"] as Phase[])(
    "from %s -> error",
    (p) => {
      expect(reduce(at(p), { type: "error", error: err })).toMatchObject({
        phase: "error",
        error: err,
      });
    },
  );
  it("from unsupported stays unsupported but keeps the error", () => {
    expect(reduce(initialState(false), { type: "error", error: err })).toMatchObject({
      phase: "unsupported",
      error: err,
    });
  });
});

describe("stop", () => {
  it.each(["listening", "thinking", "speaking"] as Phase[])("%s -> idle", (p) => {
    expect(reduce(at(p), { type: "stop" }).phase).toBe("idle");
  });
  it("unsupported stays unsupported (same object)", () => {
    const s = initialState(false);
    expect(reduce(s, { type: "stop" })).toBe(s);
  });
  it.each(["idle", "error"] as Phase[])("is ignored in %s", (p) => {
    const s = at(p);
    expect(reduce(s, { type: "stop" })).toBe(s);
  });
});

describe("unexpected events", () => {
  it("return the same state object", () => {
    const s = at("idle");
    expect(reduce(s, { type: "bogus" } as never)).toBe(s);
  });
});

describe("statusText and micLabel", () => {
  it("statusText per phase", () => {
    expect(statusText(at("idle"))).toBe("Tap the Mic, ask one of the questions below to hear an answer");
    expect(statusText(at("listening"))).toBe("Listening…");
    expect(statusText(at("thinking"))).toBe("Checking the filings…");
    expect(statusText(at("speaking"))).toBe("Answering…");
    expect(statusText(at("error", { error: err }))).toBe(err.spoken);
    expect(statusText(initialState(false))).toBe(
      "Voice input works best in Chrome or Safari. Type your question instead.",
    );
  });
  it("micLabel per phase", () => {
    expect(micLabel(at("idle"))).toBe("Ask");
    expect(micLabel(at("error"))).toBe("Ask");
    expect(micLabel(at("listening"))).toBe("Stop");
    expect(micLabel(at("thinking"))).toBe("Stop");
    expect(micLabel(at("speaking"))).toBe("Stop");
  });
});

describe("unsupported browser stays unsupported after a typed question", () => {
  const typed = (): VoiceState => reduce(initialState(false), { type: "ask", question: "q?" });

  it("ask -> answer -> spoken -> start never reaches listening", () => {
    let s = reduce(typed(), { type: "answer", answer });
    s = reduce(s, { type: "spoken" });
    expect(s.phase).toBe("unsupported");
    expect(reduce(s, { type: "start" }).phase).not.toBe("listening");
  });
  it("ask -> stop -> start never reaches listening", () => {
    const s = reduce(typed(), { type: "stop" });
    expect(s.phase).toBe("unsupported");
    expect(reduce(s, { type: "start" }).phase).not.toBe("listening");
  });
  it("ask -> error -> start never reaches listening", () => {
    const s = reduce(typed(), { type: "error", error: err });
    expect(s.phase).toBe("unsupported");
    expect(s.error).toEqual(err);
    expect(reduce(s, { type: "start" }).phase).not.toBe("listening");
  });
});
