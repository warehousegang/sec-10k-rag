// Browser speech helpers. No React here, so they can be unit-tested directly.

export const MAX_CHUNK = 200;

export interface SpeechSupport {
  recognize: boolean;
  speak: boolean;
}

type SpeechWindow = {
  SpeechRecognition?: unknown;
  webkitSpeechRecognition?: unknown;
  speechSynthesis?: unknown;
};

/** Safari and older Chrome name the recognizer `webkitSpeechRecognition`. */
export function speechSupport(win: SpeechWindow | undefined = typeof window === "undefined" ? undefined : window): SpeechSupport {
  return {
    recognize: !!win && !!(win.SpeechRecognition || win.webkitSpeechRecognition),
    speak: !!win && !!win.speechSynthesis,
  };
}

const PREFERRED = /natural|neural|google us english|samantha/i;

type VoiceLike = Pick<SpeechSynthesisVoice, "name" | "lang">;

const isLang = (v: VoiceLike, re: RegExp) => re.test(v.lang.replace("_", "-"));

/** en-US preferred names, then any en-US, then any en-*, then null. */
export function pickVoice<T extends VoiceLike>(voices: readonly T[]): T | null {
  const us = voices.filter((v) => isLang(v, /^en-US$/i));
  return (
    us.find((v) => PREFERRED.test(v.name)) ??
    us[0] ??
    voices.find((v) => isLang(v, /^en(-|$)/i)) ??
    null
  );
}

/** Pack pieces into chunks of at most `max` characters, joined with a space. */
function pack(pieces: string[], max: number): string[] {
  const out: string[] = [];
  let cur = "";
  for (const p of pieces) {
    if (cur && cur.length + 1 + p.length <= max) cur += ` ${p}`;
    else {
      if (cur) out.push(cur);
      cur = p;
    }
  }
  if (cur) out.push(cur);
  return out;
}

function splitWords(text: string, max: number): string[] {
  const out: string[] = [];
  for (const w of pack(text.split(/\s+/).filter(Boolean), max)) {
    // A single "word" longer than max has nowhere else to break.
    if (w.length <= max) out.push(w);
    else for (let i = 0; i < w.length; i += max) out.push(w.slice(i, i + max));
  }
  return out;
}

function splitLong(sentence: string, max: number): string[] {
  // Commas first, then words. A period inside a number is never a boundary.
  const parts = sentence.split(/(?<=,)\s+/).flatMap((p) => (p.length <= max ? [p] : splitWords(p, max)));
  return pack(parts, max);
}

/** Chunks of at most 200 characters for speechSynthesis (Chrome cuts off long utterances). */
export function splitForSpeech(text: string, max: number = MAX_CHUNK): string[] {
  const trimmed = text.trim();
  if (!trimmed) return [];
  // A sentence ends at . ! ? followed by whitespace; "3.5" has none, so it stays whole.
  return trimmed
    .split(/(?<=[.!?]["')\]]?)\s+/)
    .filter(Boolean)
    .flatMap((s) => (s.length <= max ? [s] : splitLong(s, max)));
}
