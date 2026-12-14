import { describe, expect, it, vi } from "vitest";
import type { VoiceAnswer, VoiceError } from "./client";
import { createSession, type Recognizer, type SessionDeps } from "./session";
import type { VoiceState } from "./state";

const answer: VoiceAnswer = {
  spoken: "Apple earned a lot. It was good.",
  text: "Apple earned a lot.",
  abstained: false,
  citations: [],
  suggestions: [],
  latency_ms: 1,
  cost_usd: 0,
};
const FILLER = "Let me check the filings.";

type Pending = {
  question: string;
  signal: AbortSignal;
  resolve: (r: VoiceAnswer | VoiceError) => void;
  reject: (e: unknown) => void;
};

function setup(supported = true) {
  let now = 0;
  let nextId = 1;
  const timers = new Map<number, { at: number; fn: () => void }>();
  const rec = {
    started: 0,
    stopped: 0,
    aborted: 0,
    onInterim: (_t: string) => {},
    onFinal: (_t: string) => {},
    onError: (_n: string) => {},
    onEnd: () => {},
    start() {
      this.started++;
    },
    stop() {
      this.stopped++;
    },
    abort() {
      this.aborted++;
    },
  };
  const spoken: { chunks: string[]; done: () => void }[] = [];
  const speaker = {
    speak: (chunks: string[], done: () => void) => void spoken.push({ chunks, done }),
    cancel: vi.fn(),
  };
  const pending: Pending[] = [];
  const recognizer = vi.fn(() => rec as Recognizer);
  const deps: SessionDeps = {
    supported,
    recognizer,
    speaker,
    ask: (question, signal) =>
      new Promise((resolve, reject) => pending.push({ question, signal, resolve, reject })),
    setTimeout: (fn, ms) => {
      const id = nextId++;
      timers.set(id, { at: now + ms, fn });
      return id;
    },
    clearTimeout: (id) => void timers.delete(id as number),
  };
  const states: VoiceState[] = [];
  const session = createSession(deps, (s) => states.push(s));
  const advance = (ms: number) => {
    const end = now + ms;
    for (;;) {
      const due = [...timers.entries()].filter(([, t]) => t.at <= end).sort((a, b) => a[1].at - b[1].at)[0];
      if (!due) break;
      timers.delete(due[0]);
      now = due[1].at;
      due[1].fn();
    }
    now = end;
  };
  const flush = () => new Promise((r) => setTimeout(r, 0));
  return { session, rec, spoken, speaker, pending, states, timers, advance, flush, recognizer };
}

describe("createSession", () => {
  it("never turns the mic on before start()", () => {
    const t = setup();
    expect(t.recognizer).not.toHaveBeenCalled();
    expect(t.rec.started).toBe(0);
    expect(t.session.state.phase).toBe("idle");
  });

  it("starts unsupported when recognition is missing", () => {
    expect(setup(false).session.state.phase).toBe("unsupported");
  });

  it("happy path: listen, ask, speak, done", async () => {
    const t = setup();
    t.session.start();
    expect(t.session.state.phase).toBe("listening");
    expect(t.rec.started).toBe(1);
    t.rec.onInterim("what was");
    expect(t.session.state.transcript).toBe("what was");
    t.rec.onFinal("what was revenue?");
    expect(t.session.state.phase).toBe("thinking");
    expect(t.rec.stopped).toBe(1);
    expect(t.pending[0].question).toBe("what was revenue?");
    t.pending[0].resolve(answer);
    await t.flush();
    expect(t.session.state.phase).toBe("speaking");
    expect(t.spoken[0].chunks).toEqual(["Apple earned a lot.", "It was good."]);
    t.spoken[0].done();
    expect(t.session.state.phase).toBe("idle");
    expect(t.states.at(-1)).toBe(t.session.state);
    expect(t.timers.size).toBe(0);
  });

  it("ask(question) skips listening", async () => {
    const t = setup();
    t.session.ask("hi");
    expect(t.session.state.phase).toBe("thinking");
    expect(t.rec.started).toBe(0);
    expect(t.pending[0].question).toBe("hi");
  });

  it("ask during thinking is ignored and starts no second request", async () => {
    const t = setup();
    t.session.ask("first");
    t.session.ask("second");
    expect(t.session.state.phase).toBe("thinking");
    expect(t.pending).toHaveLength(1);
    expect(t.timers.size).toBe(1);
    t.advance(1500);
    expect(t.spoken).toHaveLength(1);
    t.pending[0].resolve(answer);
    await t.flush();
    expect(t.session.state.phase).toBe("speaking");
    expect(t.spoken).toHaveLength(1 + 1);
  });

  it("goes back to idle after 8 seconds without a result", () => {
    const t = setup();
    t.session.start();
    t.advance(7999);
    expect(t.session.state.phase).toBe("listening");
    t.advance(1);
    expect(t.session.state.phase).toBe("idle");
    expect(t.rec.aborted).toBe(1);
  });

  it("an interim result restarts the silence timeout", () => {
    const t = setup();
    t.session.start();
    t.advance(5000);
    t.rec.onInterim("hello");
    t.advance(5000);
    expect(t.session.state.phase).toBe("listening");
    t.advance(3000);
    expect(t.session.state.phase).toBe("idle");
  });

  it("says 'Let me check the filings.' once after 1.5 s", async () => {
    const t = setup();
    t.session.ask("q");
    t.advance(1499);
    expect(t.spoken).toHaveLength(0);
    t.advance(1);
    expect(t.spoken.map((s) => s.chunks)).toEqual([[FILLER]]);
    t.advance(10000);
    expect(t.spoken).toHaveLength(1);
    t.pending[0].resolve(answer);
    await t.flush();
    expect(t.speaker.cancel).toHaveBeenCalled();
    expect(t.spoken[1].chunks[0]).toBe("Apple earned a lot.");
  });

  it("does not say the filler when the answer is faster", async () => {
    const t = setup();
    t.session.ask("q");
    t.advance(1000);
    t.pending[0].resolve(answer);
    await t.flush();
    t.advance(5000);
    expect(t.spoken.map((s) => s.chunks[0])).toEqual(["Apple earned a lot."]);
  });

  it("speaks an error result", async () => {
    const t = setup();
    t.session.ask("q");
    const error: VoiceError = { kind: "limit", spoken: "Over the limit." };
    t.pending[0].resolve(error);
    await t.flush();
    expect(t.session.state.phase).toBe("error");
    expect(t.session.state.error).toEqual(error);
    expect(t.spoken[0].chunks).toEqual(["Over the limit."]);
  });

  it("stop during thinking aborts the request and ignores the late answer", async () => {
    const t = setup();
    t.session.ask("q");
    t.session.stop();
    expect(t.pending[0].signal.aborted).toBe(true);
    expect(t.session.state.phase).toBe("idle");
    expect(t.timers.size).toBe(0);
    t.pending[0].resolve(answer);
    await t.flush();
    expect(t.session.state.phase).toBe("idle");
    expect(t.spoken).toHaveLength(0);
  });

  it("stop during speaking cancels speech", async () => {
    const t = setup();
    t.session.ask("q");
    t.pending[0].resolve(answer);
    await t.flush();
    t.session.stop();
    expect(t.speaker.cancel).toHaveBeenCalled();
    expect(t.session.state.phase).toBe("idle");
    t.spoken[0].done();
    expect(t.session.state.phase).toBe("idle");
  });

  it("stop during listening stops the recognizer", () => {
    const t = setup();
    t.session.start();
    t.session.stop();
    expect(t.rec.stopped).toBe(1);
    expect(t.session.state.phase).toBe("idle");
    expect(t.timers.size).toBe(0);
  });

  it.each(["not-allowed", "service-not-allowed"])("mic denied (%s) gives an invalid error", (name) => {
    const t = setup();
    t.session.start();
    t.rec.onError(name);
    const msg = "I can't use the microphone. Allow it in your browser, or type your question instead.";
    expect(t.session.state.phase).toBe("error");
    expect(t.session.state.error).toEqual({ kind: "invalid", spoken: msg });
    expect(t.spoken[0].chunks.join(" ")).toBe(msg);
    expect(t.timers.size).toBe(0);
  });

  it("dispose clears timers and silences every callback", async () => {
    const t = setup();
    t.session.ask("q");
    const count = t.states.length;
    t.session.dispose();
    expect(t.timers.size).toBe(0);
    expect(t.pending[0].signal.aborted).toBe(true);
    expect(t.speaker.cancel).toHaveBeenCalled();
    t.pending[0].resolve(answer);
    await t.flush();
    t.advance(20000);
    expect(t.states).toHaveLength(count);
    expect(t.spoken).toHaveLength(0);

    const u = setup();
    u.session.start();
    u.session.dispose();
    expect(u.timers.size).toBe(0);
    expect(u.rec.aborted + u.rec.stopped).toBeGreaterThan(0);
    u.rec.onFinal("late");
    expect(u.pending).toHaveLength(0);
  });
});
