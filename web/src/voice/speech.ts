// Browser speech helpers. No React here so they can be unit-tested.

export const MAX_CHUNK = 200;

export interface SpeechSupport {
  recognize: boolean;
  speak: boolean;
}

/** Safari and older Chrome name the recognizer `webkitSpeechRecognition`. */
export function speechSupport(win: Window | typeof globalThis = window): SpeechSupport {
  const w = win as unknown as Record<string, unknown>;
  return {
    recognize: Boolean(w.SpeechRecognition || w.webkitSpeechRecognition),
    speak: Boolean(w.speechSynthesis),
  };
}

const PREFERRED = ["Natural", "Neural", "Google US English", "Samantha"];

/** Best English voice: preferred en-US, any en-US, any en-*, else null. */
export function pickVoice(voices: readonly SpeechSynthesisVoice[]): SpeechSynthesisVoice | null {
  const lang = (x: SpeechSynthesisVoice) => x.lang.replace("_", "-").toLowerCase();
  const us = voices.filter((x) => lang(x) === "en-us");
  return (
    us.find((x) => PREFERRED.some((p) => x.name.includes(p))) ??
    us[0] ??
    voices.find((x) => lang(x).startsWith("en-")) ??
    null
  );
}

/** Pieces ending at a boundary matched by `re`; the trailing remainder is kept. */
function pieces(text: string, re: RegExp): string[] {
  return (text.match(re) ?? [text]).map((s) => s.trim()).filter(Boolean);
}

function units(sentence: string): string[] {
  if (sentence.length <= MAX_CHUNK) return [sentence];
  return pieces(sentence, /[^,]+,|[^,]+$/g).flatMap((clause) => (clause.length <= MAX_CHUNK ? [clause] : words(clause)));
}

// Last resort: no punctuation to use, so break between words (a lone word is never cut).
function words(text: string): string[] {
  const out: string[] = [];
  let cur = "";
  for (const w of text.split(/\s+/).filter(Boolean)) {
    if (cur && cur.length + 1 + w.length > MAX_CHUNK) {
      out.push(cur);
      cur = w;
    } else cur = cur ? `${cur} ${w}` : w;
  }
  if (cur) out.push(cur);
  return out;
}

/** Chunks of at most 200 characters (Chrome cuts utterances off after ~15 s). */
export function splitForSpeech(text: string): string[] {
  const parts = pieces(text.trim(), /[^.!?]+(?:[.!?]+["')\]]*|$)/g).flatMap(units);
  const chunks: string[] = [];
  let cur = "";
  for (const p of parts) {
    if (cur && cur.length + 1 + p.length > MAX_CHUNK) {
      chunks.push(cur);
      cur = p;
    } else cur = cur ? `${cur} ${p}` : p;
  }
  if (cur) chunks.push(cur);
  return chunks;
}
