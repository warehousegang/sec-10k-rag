// Retell call logic for voice mode (FAC-73). No React here: the SDK client, fetch and timers are injected.
import type { VoiceCitation } from "./client";

export interface RetellSession {
  mode: "retell";
  access_token: string;
  call_id: string;
  ice_servers?: unknown[];
  max_seconds: number;
}

/** The slice of RetellWebClient we use (an EventEmitter with these methods). */
export interface SdkClient {
  startCall(config: { accessToken: string; callId: string; iceServers?: any[] }): Promise<void>;
  stopCall(): void;
  startAudioPlayback(): Promise<void>;
  on(event: string, fn: (...args: any[]) => void): unknown;
}

export type CallPhase = "idle" | "connecting" | "listening" | "speaking" | "ended";

export interface CallAnswer {
  text: string;
  citations: VoiceCitation[];
}

export interface CallState {
  phase: CallPhase;
  transcript: string;
  answer: CallAnswer | null;
  error: string | null;
  needsPlayback: boolean;
  secondsLeft: number | null;
}

export const INITIAL_CALL: CallState = {
  phase: "idle",
  transcript: "",
  answer: null,
  error: null,
  needsPlayback: false,
  secondsLeft: null,
};

const COUNTDOWN_FROM = 15;

/** POST /api/voice/session. Anything but a complete retell session (or any failure) means browser voice. */
export async function fetchSession(fetchFn: typeof fetch): Promise<RetellSession | { mode: "browser" }> {
  try {
    const res = await fetchFn("/api/voice/session", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: "{}",
    });
    if (!res.ok) return { mode: "browser" };
    const d = await res.json();
    if (
      d?.mode === "retell" &&
      typeof d.access_token === "string" &&
      typeof d.call_id === "string" &&
      typeof d.max_seconds === "number" &&
      d.max_seconds > 0
    ) {
      return d as RetellSession;
    }
  } catch {
    // fall through
  }
  return { mode: "browser" };
}

interface Utterance {
  role?: string;
  content?: string;
  name?: string;
  tool_call_id?: string;
}

/** The latest ask_10k tool result in a transcript, or null (invalid JSON, another tool, no text). */
export function parseAskResult(transcript: Utterance[]): CallAnswer | null {
  for (let i = transcript.length - 1; i >= 0; i--) {
    const u = transcript[i];
    if (u.role !== "tool_call_result") continue;
    const call = transcript.find((t) => t.role === "tool_call_invocation" && t.tool_call_id === u.tool_call_id);
    if (call?.name !== "ask_10k") continue;
    try {
      const d = JSON.parse(u.content ?? "");
      if (typeof d?.text !== "string") continue;
      return { text: d.text, citations: Array.isArray(d.citations) ? d.citations : [] };
    } catch {
      continue;
    }
  }
  return null;
}

function lastTurn(transcript: Utterance[]): string | null {
  for (let i = transcript.length - 1; i >= 0; i--) {
    const u = transcript[i];
    if ((u.role === "agent" || u.role === "user") && u.content) return u.content;
  }
  return null;
}

export interface CallDeps {
  client: SdkClient;
  setInterval(fn: () => void, ms: number): unknown;
  clearInterval(handle: unknown): void;
  onChange(state: CallState): void;
  /** Called once after a failure; the page then runs the browser voice flow. */
  onFallback(): void;
}

export interface Call {
  start(session: RetellSession): Promise<void>;
  end(): void;
  resumeAudio(): Promise<void>;
  dispose(): void;
}

export interface ControllerDeps extends Omit<CallDeps, "client"> {
  fetch: typeof fetch;
  makeClient(): SdkClient;
}

export interface Controller {
  /** Call from a tap. Resolves to "retell" when a call started, else "browser". */
  begin(): Promise<"retell" | "browser">;
  end(): void;
  resumeAudio(): void;
  /** Unmount: stops any call, and a session fetch still in flight never starts one. */
  dispose(): void;
}

export function createController(deps: ControllerDeps): Controller {
  let call: Call | null = null;
  let busy = false;
  let live = false;
  let disposed = false;
  return {
    async begin() {
      if (busy || live) return "retell";
      busy = true;
      try {
        const session = await fetchSession(deps.fetch);
        if (disposed) return "browser";
        if (session.mode !== "retell") return "browser";
        call?.dispose();
        call = createCall({
          ...deps,
          client: deps.makeClient(),
          onChange: (s) => {
            live = s.phase !== "ended";
            deps.onChange(s);
          },
        });
        live = true;
        void call.start(session);
        return "retell";
      } finally {
        busy = false;
      }
    },
    end: () => call?.end(),
    resumeAudio: () => void call?.resumeAudio(),
    dispose() {
      disposed = true;
      call?.dispose();
    },
  };
}

export function createCall(deps: CallDeps): Call {
  const { client } = deps;
  let state = INITIAL_CALL;
  let timer: unknown = null;
  let stopped = false;
  let connected = false;

  const set = (patch: Partial<CallState>) => {
    state = { ...state, ...patch };
    deps.onChange(state);
  };
  const clear = () => {
    if (timer !== null) deps.clearInterval(timer);
    timer = null;
  };
  // The one exit: stop the SDK once, clear the timer.
  const finish = (patch: Partial<CallState>): boolean => {
    if (stopped) return false;
    stopped = true;
    clear();
    try {
      client.stopCall();
    } catch {
      // already gone
    }
    set({ phase: "ended", needsPlayback: false, secondsLeft: null, ...patch });
    return true;
  };
  const fail = (message: string) => {
    if (finish({ error: message })) deps.onFallback();
  };

  client.on("call_started", () => {});
  client.on("call_ready", () => {
    if (stopped) return;
    connected = true;
    set({ phase: "listening" });
    client.startAudioPlayback().catch(() => !stopped && set({ needsPlayback: true }));
  });
  client.on("agent_start_talking", () => !stopped && set({ phase: "speaking" }));
  client.on("agent_stop_talking", () => !stopped && set({ phase: "listening" }));
  client.on("update", (e: { transcript?: Utterance[] }) => {
    if (stopped || !Array.isArray(e?.transcript)) return;
    const turn = lastTurn(e.transcript);
    const answer = parseAskResult(e.transcript);
    set({ ...(turn !== null ? { transcript: turn } : {}), ...(answer ? { answer } : {}) });
  });
  client.on("call_ended", () => {
    if (stopped) return;
    if (connected) finish({});
    else fail("The call dropped. Switching to browser voice.");
  });
  client.on("error", () => fail("The voice call had a problem. Switching to browser voice."));

  return {
    async start(session) {
      set({ ...INITIAL_CALL, phase: "connecting" });
      let left = Math.floor(session.max_seconds);
      timer = deps.setInterval(() => {
        left -= 1;
        if (left <= 0) finish({});
        else if (left <= COUNTDOWN_FROM) set({ secondsLeft: left });
      }, 1000);
      try {
        await client.startCall({
          accessToken: session.access_token,
          callId: session.call_id,
          iceServers: session.ice_servers,
        });
      } catch (e) {
        const denied = (e as { name?: string })?.name === "NotAllowedError";
        fail(
          denied
            ? "Microphone access was denied. Switching to browser voice."
            : "Couldn't start the call. Switching to browser voice.",
        );
      }
    },
    end: () => void finish({}),
    async resumeAudio() {
      try {
        await client.startAudioPlayback();
        if (!stopped) set({ needsPlayback: false });
      } catch {
        // keep the button
      }
    },
    dispose: () => void finish({}),
  };
}
