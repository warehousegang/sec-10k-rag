// Pure helpers for the voice page. No React here.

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
