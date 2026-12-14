import { describe, expect, it, vi } from "vitest";
import {
  createCall,
  createController,
  fetchSession,
  parseAskResult,
  type CallState,
  type RetellSession,
  type SdkClient,
} from "./retell";

const SESSION: RetellSession = {
  mode: "retell",
  access_token: "tok",
  call_id: "call_1",
  ice_servers: [{ urls: "stun:x" }],
  max_seconds: 60,
};

function jsonFetch(body: unknown, ok = true): typeof fetch {
  return vi.fn(async () => ({ ok, json: async () => body })) as unknown as typeof fetch;
}

class Emitter {
  private fns = new Map<string, Array<(...a: any[]) => void>>();
  on(event: string, fn: (...a: any[]) => void) {
    this.fns.set(event, [...(this.fns.get(event) ?? []), fn]);
    return this;
  }
  emit(event: string, ...args: unknown[]) {
    for (const fn of this.fns.get(event) ?? []) fn(...args);
  }
}

class FakeClient extends Emitter implements SdkClient {
  startCall = vi.fn(async (_c: unknown) => {});
  stopCall = vi.fn();
  startAudioPlayback = vi.fn(async () => {});
}

function setup(session: RetellSession = SESSION) {
  const client = new FakeClient();
  let tick: (() => void) | null = null;
  const clearInterval = vi.fn(() => {
    tick = null;
  });
  const states: CallState[] = [];
  const onFallback = vi.fn();
  const call = createCall({
    client,
    setInterval: (fn) => {
      tick = fn;
      return 1;
    },
    clearInterval,
    onChange: (s) => states.push(s),
    onFallback,
  });
  const last = () => states[states.length - 1];
  const seconds = (n: number) => {
    for (let i = 0; i < n; i++) tick?.();
  };
  return { client, call, clearInterval, onFallback, last, seconds, session };
}

const invocation = { role: "tool_call_invocation", tool_call_id: "t1", name: "ask_10k", arguments: "{}" };
const result = (content: string, id = "t1") => ({ role: "tool_call_result", tool_call_id: id, content, successful: true });

describe("fetchSession", () => {
  it("routes retell, browser, any reason and errors", async () => {
    expect((await fetchSession(jsonFetch(SESSION))).mode).toBe("retell");
    expect((await fetchSession(jsonFetch({ mode: "browser" }))).mode).toBe("browser");
    expect((await fetchSession(jsonFetch({ mode: "browser", reason: "budget" }))).mode).toBe("browser");
    expect((await fetchSession(jsonFetch({ mode: "openai", client_secret: "x" }))).mode).toBe("browser");
    expect((await fetchSession(jsonFetch({}, false))).mode).toBe("browser");
    const boom = vi.fn(async () => {
      throw new Error("offline");
    }) as unknown as typeof fetch;
    expect((await fetchSession(boom)).mode).toBe("browser");
  });

  it("POSTs /api/voice/session", async () => {
    const f = jsonFetch({ mode: "browser" });
    await fetchSession(f);
    expect(f).toHaveBeenCalledWith("/api/voice/session", expect.objectContaining({ method: "POST" }));
  });
});

describe("parseAskResult", () => {
  const answer = JSON.stringify({ text: "Revenue grew.", citations: [{ n: 1, ticker: "AAPL", url: "https://x" }] });
  it("reads an ask_10k result", () => {
    const r = parseAskResult([invocation, result(answer)] as never);
    expect(r?.text).toBe("Revenue grew.");
    expect(r?.citations).toHaveLength(1);
  });
  it("ignores invalid JSON", () => {
    expect(parseAskResult([invocation, result("not json")] as never)).toBeNull();
  });
  it("ignores another tool", () => {
    expect(parseAskResult([{ ...invocation, name: "other" }, result(answer)] as never)).toBeNull();
  });
});

describe("createController", () => {
  function make(session: unknown) {
    const client = new FakeClient();
    const onFallback = vi.fn();
    const controller = createController({
      fetch: jsonFetch(session),
      makeClient: () => client,
      setInterval: () => 1,
      clearInterval: vi.fn(),
      onChange: () => {},
      onFallback,
    });
    return { client, controller, onFallback };
  }

  it("passes a call failure to onFallback so the page can start browser voice", async () => {
    const { client, controller, onFallback } = make(SESSION);
    expect(await controller.begin()).toBe("retell");
    client.emit("error", new Error("boom"));
    expect(onFallback).toHaveBeenCalledTimes(1);
  });

  it("does not start a call if disposed while the session fetch is pending", async () => {
    const { client, controller } = make(SESSION);
    const pending = controller.begin();
    controller.dispose();
    expect(await pending).toBe("browser");
    expect(client.startCall).not.toHaveBeenCalled();
  });

  it("dispose stops a running call once", async () => {
    const { client, controller } = make(SESSION);
    await controller.begin();
    controller.dispose();
    controller.dispose();
    expect(client.stopCall).toHaveBeenCalledTimes(1);
  });
});

describe("createCall", () => {
  it("passes the three fields to startCall and tracks phases", async () => {
    const { client, call, last } = setup();
    await call.start(SESSION);
    expect(client.startCall).toHaveBeenCalledWith({
      accessToken: "tok",
      callId: "call_1",
      iceServers: [{ urls: "stun:x" }],
    });
    expect(last().phase).toBe("connecting");
    client.emit("call_ready");
    expect(last().phase).toBe("listening");
    client.emit("agent_start_talking");
    expect(last().phase).toBe("speaking");
    client.emit("agent_stop_talking");
    expect(last().phase).toBe("listening");
  });

  it("shows the last turn and the ask_10k answer", async () => {
    const { client, call, last } = setup();
    await call.start(SESSION);
    client.emit("update", {
      transcript: [
        { role: "user", content: "Hi" },
        { role: "agent", content: "Hello there" },
      ],
    });
    expect(last().transcript).toBe("Hello there");
    client.emit("update", {
      transcript: [invocation, result(JSON.stringify({ text: "A", citations: [] }))],
    });
    expect(last().answer?.text).toBe("A");
  });

  it("hangs up once at max_seconds, with a countdown in the last 15s", async () => {
    const { client, call, last, seconds, clearInterval } = setup();
    await call.start({ ...SESSION, max_seconds: 20 });
    seconds(4);
    expect(last().secondsLeft).toBeNull();
    seconds(1);
    expect(last().secondsLeft).toBe(15);
    seconds(15);
    expect(client.stopCall).toHaveBeenCalledTimes(1);
    expect(last().phase).toBe("ended");
    expect(clearInterval).toHaveBeenCalled();
    seconds(3);
    expect(client.stopCall).toHaveBeenCalledTimes(1);
  });

  it("end, call_ended and dispose do not double-stop", async () => {
    const { client, call, last } = setup();
    await call.start(SESSION);
    call.end();
    client.emit("call_ended");
    call.dispose();
    expect(client.stopCall).toHaveBeenCalledTimes(1);
    expect(last().phase).toBe("ended");
  });

  it("call_ended alone stops once", async () => {
    const { client, call } = setup();
    await call.start(SESSION);
    client.emit("call_ended");
    client.emit("call_ended");
    expect(client.stopCall).toHaveBeenCalledTimes(1);
  });

  it("an SDK error shows a message and falls back to browser voice", async () => {
    const { client, call, last, onFallback } = setup();
    await call.start(SESSION);
    client.emit("error", new Error("boom"));
    expect(last().error).toBeTruthy();
    expect(onFallback).toHaveBeenCalledTimes(1);
    expect(client.stopCall).toHaveBeenCalledTimes(1);
    client.emit("error", new Error("again"));
    expect(onFallback).toHaveBeenCalledTimes(1);
  });

  it("mic denied falls back with a clear message", async () => {
    const { client, call, last, onFallback } = setup();
    client.startCall.mockRejectedValueOnce(Object.assign(new Error("no"), { name: "NotAllowedError" }));
    await call.start(SESSION);
    expect(last().error).toMatch(/microphone/i);
    expect(onFallback).toHaveBeenCalledTimes(1);
  });

  it("hanging up after connecting is not a failure; a call that ends before connecting is", async () => {
    const a = setup();
    await a.call.start(SESSION);
    a.client.emit("call_ready");
    a.call.end();
    expect(a.onFallback).not.toHaveBeenCalled();
    const b = setup();
    await b.call.start(SESSION);
    b.client.emit("call_ended");
    expect(b.onFallback).toHaveBeenCalledTimes(1);
  });

  it("blocked audio shows Tap to hear, which calls startAudioPlayback", async () => {
    const { client, call, last } = setup();
    client.startAudioPlayback.mockRejectedValueOnce(new Error("blocked"));
    await call.start(SESSION);
    client.emit("call_ready");
    await Promise.resolve();
    await Promise.resolve();
    expect(last().needsPlayback).toBe(true);
    await call.resumeAudio();
    expect(client.startAudioPlayback).toHaveBeenCalledTimes(2);
    expect(last().needsPlayback).toBe(false);
  });
});
