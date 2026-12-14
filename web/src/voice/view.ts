// Pure helpers for the voice page. No React here.
import type { Phase } from "./state";

export interface SourceLike {
  ticker: string;
  fiscal_year: number;
  item: string;
  page?: number | null;
}

/** "AAPL FY2025 · Item 7 · p. 41"; the page is left out when it is missing. */
export function sourceLabel(c: SourceLike): string {
  const base = `${c.ticker} FY${c.fiscal_year} · ${c.item}`;
  return c.page ? `${base} · p. ${c.page}` : base;
}

/** The first `n` unique, non-blank questions. */
export function pickExamples(examples: string[], n: number): string[] {
  const seen = new Set<string>();
  for (const e of examples) {
    const q = e.trim();
    if (q) seen.add(q);
    if (seen.size >= n) break;
  }
  return [...seen];
}

/**
 * What to list under the answer. In a call the questions are plain text (you can't tap one into a
 * live call) under a heading; the answer's suggestions replace the examples only when it has some.
 * Outside a call it is the old behaviour: the suggestions (or the examples before any answer), tappable.
 */
export function promptList(s: {
  inCall: boolean;
  // Retell answers carry no suggestions; `text` keeps TypeScript's weak-type check happy.
  answer: { text: string; suggestions?: string[] } | null | undefined;
  examples: string[];
}): { heading: string | null; items: string[]; tappable: boolean } {
  const suggestions = s.answer?.suggestions ?? [];
  if (!s.inCall) return { heading: null, items: s.answer ? suggestions : s.examples, tappable: true };
  return { heading: "Try asking:", items: suggestions.length > 0 ? suggestions : s.examples, tappable: false };
}

export type MicAction = "begin" | "end-call" | "start-browser" | "stop-browser" | "none";

/**
 * What a tap on the big mic does. Retell counts as possible until begin() has said "browser"
 * (`retellTried`); it needs no browser speech recognition, so unsupported browsers can still call.
 */
export function micAction(s: { inCall: boolean; phase: Phase; retellTried: boolean }): MicAction {
  if (s.inCall) return "end-call";
  if (s.phase === "listening" || s.phase === "thinking" || s.phase === "speaking") return "stop-browser";
  if (!s.retellTried) return "begin";
  return s.phase === "unsupported" ? "none" : "start-browser";
}

export function voiceModeFromUrl(search: string): boolean {
  return new URLSearchParams(search).get("mode") === "voice";
}

/** Sets or drops `mode=voice`, keeping every other parameter. */
export function urlWithMode(search: string, on: boolean): string {
  const p = new URLSearchParams(search);
  if (on) p.set("mode", "voice");
  else p.delete("mode");
  return `?${p}`;
}
