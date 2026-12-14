// Client for POST /api/voice/ask (FAC-57). No React here.

export interface VoiceCitation {
  n: number;
  ticker: string;
  fiscal_year: number;
  item: string;
  page: number;
  url: string;
}

export interface VoiceAnswer {
  spoken: string;
  text: string;
  abstained: boolean;
  citations: VoiceCitation[];
  suggestions: string[];
  latency_ms: number;
  cost_usd: number;
}

export type VoiceErrorKind = "limit" | "busy" | "invalid" | "network";

export interface VoiceError {
  kind: VoiceErrorKind;
  spoken: string;
}

export const DEFAULT_SPOKEN: Record<VoiceErrorKind, string> = {
  limit: "The demo has reached its limit for now. Please try again later.",
  busy: "I'm busy right now. Please try again in a moment.",
  invalid: "Sorry, I couldn't use that question. Please try asking it differently.",
  network: "I couldn't reach the server. Check your connection and try again.",
};

export function isVoiceError(r: VoiceAnswer | VoiceError): r is VoiceError {
  return "kind" in r;
}

function kindFor(status: number): VoiceErrorKind {
  if (status === 429) return "limit";
  if (status >= 500) return "busy";
  return "invalid";
}

async function serverSpoken(res: Response): Promise<string | undefined> {
  try {
    const body = await res.json();
    const s = body?.spoken ?? body?.detail?.spoken;
    return typeof s === "string" && s.trim() ? s : undefined;
  } catch {
    return undefined;
  }
}

function isAbort(e: unknown, signal: AbortSignal): boolean {
  return signal.aborted || (typeof e === "object" && e !== null && (e as { name?: string }).name === "AbortError");
}

/** Never throws for a server response; only an aborted request rejects (AbortError). */
export async function askVoice(question: string, signal: AbortSignal): Promise<VoiceAnswer | VoiceError> {
  let res: Response;
  try {
    res = await fetch("/api/voice/ask", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question }),
      signal,
    });
  } catch (e) {
    if (isAbort(e, signal)) throw e;
    return { kind: "network", spoken: DEFAULT_SPOKEN.network };
  }
  try {
    if (!res.ok) {
      const kind = kindFor(res.status);
      return { kind, spoken: (await serverSpoken(res)) ?? DEFAULT_SPOKEN[kind] };
    }
    return (await res.json()) as VoiceAnswer;
  } catch (e) {
    if (isAbort(e, signal)) throw e;
    return { kind: "network", spoken: DEFAULT_SPOKEN.network };
  }
}
