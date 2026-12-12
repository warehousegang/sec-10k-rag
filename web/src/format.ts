export function ms(v: number | undefined): string {
  if (v === undefined) return "–";
  return v >= 1000 ? `${(v / 1000).toFixed(1)} s` : `${Math.round(v)} ms`;
}

export function usd(v: number): string {
  if (v === 0) return "$0";
  return v < 0.01 ? `$${v.toFixed(4)}` : `$${v.toFixed(3)}`;
}

/** "CATERPILLAR INC" -> "Caterpillar Inc" (EDGAR names are often upper case). */
export function companyName(name: string): string {
  if (name !== name.toUpperCase()) return name;
  return name
    .toLowerCase()
    .replace(/\b([a-z])/g, (c) => c.toUpperCase())
    .replace(/&([a-z])/g, (_, c) => `&${c.toUpperCase()}`);
}

export function where(item: string, pageStart: number, pageEnd?: number): string {
  const it = item ? `Item ${item}` : "Report";
  const pages = pageEnd && pageEnd !== pageStart ? `pp. ${pageStart}–${pageEnd}` : `p. ${pageStart}`;
  return `${it} · ${pages}`;
}

export function num(v: number | undefined, digits = 2): string {
  return v === undefined ? "–" : v.toFixed(digits);
}
