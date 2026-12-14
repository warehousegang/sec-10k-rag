// Client for POST /api/voice/ask (Voice 2/4). No React here.

import type { Citation } from "../api";

/** Successful /api/voice/ask response. */
export interface VoiceAnswer {
  /** Text written to be read aloud. */
  spoken: string;
  /** Full answer text with citation markers. */
  text: string;
  citations: Citation[];
  abstained: boolean;
}

export type VoiceErrorKind = "limit" | "busy" | "invalid" | "network";

export interface VoiceError {
  kind: VoiceErrorKind;
  spoken: string;
}

export type VoiceResult = { ok: true; response: VoiceAnswer } | { ok: false; error: VoiceError };

const DEFAULT_SPOKEN: Record<VoiceErrorKind, string> = {
  limit: "You have asked a lot of questions. Please try again in a little while.",
  busy: "I'm busy right now. Please try again in a moment.",
  invalid: "Sorry, I couldn't understand that question. Please try asking it again.",
  network: "I couldn't reach the server. Check your connection and try again.",
};

function kindFor(status: number): VoiceErrorKind {
  if (status === 429) return "limit";
  if (status === 503) return "busy";
  if (status === 422) return "invalid";
  return "network";
}

/** Asks a question by voice. Rejects with AbortError when aborted; other failures are mapped. */
export async function askVoice(question: string, signal: AbortSignal): Promise<VoiceResult> {
  let r: Response;
  try {
    r = await fetch("/api/voice/ask", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ question }),
      signal,
    });
  } catch (e) {
    if (e instanceof DOMException && e.name === "AbortError") throw e;
    if (signal.aborted) throw e;
    return { ok: false, error: { kind: "network", spoken: DEFAULT_SPOKEN.network } };
  }
  if (r.ok) return { ok: true, response: (await r.json()) as VoiceAnswer };
  const kind = kindFor(r.status);
  const body = await r.json().catch(() => null);
  const spoken = typeof body?.spoken === "string" && body.spoken ? body.spoken : DEFAULT_SPOKEN[kind];
  return { ok: false, error: { kind, spoken } };
}
