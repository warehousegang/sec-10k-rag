// Types and client for the FastAPI backend (src/tenk/api/main.py).

export interface Variant {
  id: string;
  label: string;
  summary: string;
  recall_at_10: number;
}

export interface Company {
  ticker: string;
  name: string;
  fiscal_years: number[];
}

export interface ExampleGroup {
  id: string;
  label: string;
  hint: string;
  questions: string[];
}

export interface Config {
  default_variant: string;
  variants: Variant[];
  examples: string[];
  example_groups: ExampleGroup[];
  answer_model: string;
  passages: number;
  min_rerank: number;
  companies: Company[];
}

export interface Scores {
  dense?: number;
  bm25?: number;
  dense_rank?: number;
  bm25_rank?: number;
  dense_latest_rank?: number;
  bm25_latest_rank?: number;
  rrf?: number;
  pre_rerank_rank?: number;
  pre_rerank_score?: number;
  rerank?: number;
}

export interface Candidate {
  chunk_id: number;
  rank: number;
  score: number;
  ticker: string;
  company: string;
  fiscal_year: number;
  item: string;
  heading: string;
  page_start: number;
  page_end: number;
  kind: string;
  text: string;
  url: string;
  sent_to_model: boolean;
  scores: Scores;
}

export interface Retrieval {
  variant: string;
  retriever: string;
  stages: { dense: boolean; bm25: boolean; scope: boolean; rerank: string | null };
  scope: {
    tickers: string[];
    years: number[];
    filings: [string, number][];
    latest_preferred: boolean;
  };
  sub_searches: number;
  timings_ms: Record<string, number>;
  retrieval_cached: boolean;
  candidates: Candidate[];
}

export interface Citation {
  n: number;
  chunk_id: number;
  ticker: string;
  fiscal_year: number;
  item: string;
  page: number;
  cited_text: string;
  url: string;
}

export interface Segment {
  text: string;
  citations: Citation[];
}

export interface DeclineNote {
  text: string;
  segments: Segment[];
  citations: Citation[];
  suggestions: string[];
}

export interface Done {
  text: string;
  abstained: boolean;
  decline: DeclineNote | null;
  abstain_reason: "weak_retrieval" | "model" | null;
  citations: Citation[];
  top_rerank: number | null;
  min_rerank: number | null;
  model: string;
  llm_cached: boolean;
  llm_calls: number;
  cost_usd: number;
  timings_ms: Record<string, number>;
  latency_ms: number;
}

export type AskEvent =
  | { event: "retrieval"; data: Retrieval }
  | { event: "delta"; data: { text: string } }
  | { event: "segment"; data: Segment }
  | { event: "done"; data: Done }
  | { event: "error"; data: { message: string } };

export async function fetchConfig(): Promise<Config> {
  const r = await fetch("/api/config");
  if (!r.ok) throw new Error(`config: HTTP ${r.status}`);
  return r.json();
}

/** Streams /api/ask as parsed server-sent events. */
export async function* ask(q: string, variant: string, signal: AbortSignal): AsyncGenerator<AskEvent> {
  const params = new URLSearchParams({ q, variant });
  const r = await fetch(`/api/ask?${params}`, { signal });
  if (!r.ok || !r.body) {
    // Rate limits (429) and a busy server (503) explain themselves in `detail`.
    const body = await r.json().catch(() => null);
    throw new Error(typeof body?.detail === "string" ? body.detail : `HTTP ${r.status}`);
  }
  const reader = r.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) return;
    buffer += value;
    let end: number;
    while ((end = buffer.indexOf("\n\n")) >= 0) {
      const raw = buffer.slice(0, end);
      buffer = buffer.slice(end + 2);
      let event = "message";
      let data = "";
      for (const line of raw.split("\n")) {
        if (line.startsWith("event: ")) event = line.slice(7);
        else if (line.startsWith("data: ")) data += line.slice(6);
      }
      yield { event, data: JSON.parse(data) } as AskEvent;
    }
  }
}
