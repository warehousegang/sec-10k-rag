import type { Citation } from "./api";
import { ms, usd, where } from "./format";
import { isTable, RichText } from "./Text";
import type { Run } from "./useAsk";

interface Props {
  run: Run;
  passages: number;
  focus: number | null; // chunk id under the pointer, in either panel
  onFocus: (chunkId: number | null) => void;
  onOpen: (chunkId: number) => void;
}

function Marker({ c, focus, onFocus, onOpen }: { c: Citation } & Omit<Props, "run" | "passages">) {
  return (
    <button
      className={`marker${focus === c.chunk_id ? " is-focus" : ""}`}
      onMouseEnter={() => onFocus(c.chunk_id)}
      onMouseLeave={() => onFocus(null)}
      onFocus={() => onFocus(c.chunk_id)}
      onBlur={() => onFocus(null)}
      onClick={() => onOpen(c.chunk_id)}
      aria-label={`Citation ${c.n}: ${c.ticker} fiscal ${c.fiscal_year}, show passage in the trace`}
    >
      {c.n}
      <span className="marker-tip" role="tooltip">
        <span className="marker-tip-src">
          {c.ticker} FY{c.fiscal_year} · {where(c.item, c.page)}
        </span>
        {isTable(c.cited_text) ? "Table rows from the filing (see Sources)" : `“${c.cited_text.trim()}”`}
      </span>
    </button>
  );
}

export function Answer({ run, passages, focus, onFocus, onOpen }: Props) {
  const { done, retrieval } = run;
  const citations = done?.citations ?? dedupe(run.segments.flatMap((s) => s.citations));
  const writing = run.status === "generating" || run.status === "retrieving";

  if (run.status === "error") {
    return (
      <div className="answer">
        <p className="callout is-error">{run.error}</p>
      </div>
    );
  }

  if (done?.abstained) {
    const weak = done.abstain_reason === "weak_retrieval";
    return (
      <div className="answer">
        <div className="callout is-declined">
          <div className="callout-title">No answer: {weak ? "retrieval too weak" : "not in the passages"}</div>
          <p>
            {weak ? (
              <>
                The best passage scored <b className="mono">{done.top_rerank?.toFixed(2)}</b> with the cross-encoder, below
                the <b className="mono">{done.min_rerank?.toFixed(1)}</b> threshold set on the dev questions, so the model
                was never called.
              </>
            ) : (
              <>
                Claude read the top {passages} passages and found nothing that answers the question, so it declined instead
                of guessing. On the evaluation sets it declined all 32 unanswerable questions.
              </>
            )}
          </p>
        </div>
        <Stats run={run} />
      </div>
    );
  }

  return (
    <div className="answer">
      {run.status === "retrieving" && <Skeleton label="Finding passages" />}
      {run.status === "generating" && !run.segments.length && !run.partial && retrieval && (
        <Skeleton label={`Reading ${Math.min(passages, retrieval.candidates.length)} passages`} />
      )}
      <p className="answer-text">
        {run.segments.map((s, i) => (
          <span key={i} className={s.citations.some((c) => c.chunk_id === focus) ? "seg is-focus" : "seg"}>
            {s.text}
            {dedupe(s.citations).map((c) => (
              <Marker key={c.n} c={c} focus={focus} onFocus={onFocus} onOpen={onOpen} />
            ))}
          </span>
        ))}
        {run.partial && <span className="seg is-partial">{run.partial}</span>}
        {writing && (run.segments.length > 0 || run.partial) && <span className="caret" aria-hidden />}
      </p>

      {citations.length > 0 && (
        <ol className="sources">
          {citations.map((c) => (
            <li
              key={c.n}
              className={focus === c.chunk_id ? "is-focus" : ""}
              onMouseEnter={() => onFocus(c.chunk_id)}
              onMouseLeave={() => onFocus(null)}
            >
              <span className="sources-n">{c.n}</span>
              <div>
                <div className="sources-meta">
                  <b>{c.ticker}</b> FY{c.fiscal_year} 10-K · {where(c.item, c.page)}
                  <a href={c.url} target="_blank" rel="noreferrer">
                    Open on sec.gov ↗
                  </a>
                </div>
                {isTable(c.cited_text) ? (
                  <div className="sources-quote is-table">
                    <RichText text={c.cited_text.trim()} />
                  </div>
                ) : (
                  <q className="sources-quote">{c.cited_text.trim().replace(/\s*\n\s*/g, "\n")}</q>
                )}
              </div>
            </li>
          ))}
        </ol>
      )}
      <Stats run={run} />
    </div>
  );
}

function Stats({ run }: { run: Run }) {
  const d = run.done;
  if (!d) return null;
  const parts = [
    `${ms(d.latency_ms)} total`,
    run.firstTokenMs && d.llm_calls ? `first token ${ms(run.firstTokenMs)}` : null,
    d.llm_calls ? (d.llm_cached ? "LLM response from cache" : `${usd(d.cost_usd)} LLM cost`) : "no LLM call",
    d.llm_calls ? d.model : null,
  ].filter(Boolean);
  return <div className="stats">{parts.join("  ·  ")}</div>;
}

function Skeleton({ label }: { label: string }) {
  return (
    <div className="skeleton" aria-live="polite">
      <span className="pulse" /> {label}…
      <div className="skeleton-lines">
        <span />
        <span />
        <span />
      </div>
    </div>
  );
}

function dedupe(cs: Citation[]): Citation[] {
  const seen = new Set<number>();
  return cs.filter((c) => !seen.has(c.n) && seen.add(c.n));
}
