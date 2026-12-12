import { Fragment, useEffect, useMemo, useRef, useState } from "react";
import type { Candidate, Citation, Retrieval } from "./api";
import { ms, num, where } from "./format";
import { findRanges, RichText } from "./Text";
import type { Run } from "./useAsk";

interface Props {
  run: Run;
  passages: number;
  totalFilings: number;
  focus: number | null;
  onFocus: (chunkId: number | null) => void;
  open: number | null;
  onOpen: (chunkId: number | null) => void;
  compact?: boolean;
}

export function Trace({ run, passages, totalFilings, focus, onFocus, open, onOpen, compact }: Props) {
  const r = run.retrieval;
  const [showAll, setShowAll] = useState(false);
  const citedBy = useMemo(() => {
    const m = new Map<number, Citation[]>();
    const all = run.done?.citations ?? run.segments.flatMap((s) => s.citations);
    for (const c of all) {
      const list = m.get(c.chunk_id) ?? [];
      if (!list.some((x) => x.n === c.n)) list.push(c);
      m.set(c.chunk_id, list);
    }
    return m;
  }, [run.done, run.segments]);

  // Opening a passage from the answer reveals it even when it is below the fold.
  useEffect(() => {
    if (open === null || !r) return;
    const idx = r.candidates.findIndex((c) => c.chunk_id === open);
    if (idx >= visibleCount(compact)) setShowAll(true);
  }, [open, r, compact]);

  if (!r) {
    return (
      <div className="trace">
        <Stages run={run} passages={passages} />
        <div className="trace-wait">{run.status === "error" ? "" : "Running retrieval…"}</div>
      </div>
    );
  }

  const reranked = !!r.stages.rerank;
  const rows = showAll ? r.candidates : r.candidates.slice(0, visibleCount(compact));
  const citedCount = r.candidates.filter((c) => citedBy.has(c.chunk_id)).length;

  return (
    <div className="trace">
      <Stages run={run} passages={passages} />
      <Scope r={r} totalFilings={totalFilings} />

      <div className="cands-head">
        <h4>
          Candidates <span className="muted">· {r.candidates.length} after fusion{reranked ? " and rerank" : ""}</span>
        </h4>
        <div className="legend">
          <span className="chip is-sent">sent to model</span>
          <span className="chip is-cited">cited</span>
          {citedCount > 0 && <span className="muted">{citedCount} cited</span>}
        </div>
      </div>

      <div className="cands-scroll">
        <table className="cands">
          <thead>
            <tr>
              <th className="num">#</th>
              {reranked && (
                <th className="num" title="Change in rank made by the cross-encoder (rank before → after)">
                  Δ rerank
                </th>
              )}
              <th>Passage</th>
              {!compact && r.stages.dense && (
                <th className="num" title="Rank in the dense (embedding) search">
                  dense
                </th>
              )}
              {!compact && r.stages.bm25 && (
                <th className="num" title="Rank in the BM25 keyword search">
                  BM25
                </th>
              )}
              {!compact && r.stages.dense && r.stages.bm25 && (
                <th className="num" title="Reciprocal rank fusion score: Σ 1/(60 + rank)">
                  RRF
                </th>
              )}
              <th className="num" title={reranked ? "Cross-encoder logit (ms-marco MiniLM)" : "Cosine similarity"}>
                {reranked ? "rerank" : "cosine"}
              </th>
            </tr>
          </thead>
          <tbody>
            {rows.map((c) => (
              <Fragment key={c.chunk_id}>
                {c.rank === passages + 1 && (
                  <tr className="cutoff">
                    <td colSpan={8}>
                      <span>↑ top {passages} sent to Claude · below this line the model never sees</span>
                    </td>
                  </tr>
                )}
                <Row
                  c={c}
                  r={r}
                  compact={compact}
                  cites={citedBy.get(c.chunk_id)}
                  focus={focus === c.chunk_id}
                  open={open === c.chunk_id}
                  onFocus={onFocus}
                  onToggle={() => onOpen(open === c.chunk_id ? null : c.chunk_id)}
                />
              </Fragment>
            ))}
          </tbody>
        </table>
      </div>
      {r.candidates.length > visibleCount(compact) && (
        <button className="link-btn" onClick={() => setShowAll(!showAll)}>
          {showAll ? "Show fewer" : `Show all ${r.candidates.length} candidates`}
        </button>
      )}
    </div>
  );
}

const visibleCount = (compact?: boolean) => (compact ? 10 : 12);

function Row(props: {
  c: Candidate;
  r: Retrieval;
  compact?: boolean;
  cites?: Citation[];
  focus: boolean;
  open: boolean;
  onFocus: (id: number | null) => void;
  onToggle: () => void;
}) {
  const { c, r, compact, cites, focus, open, onFocus, onToggle } = props;
  const ref = useRef<HTMLTableRowElement>(null);
  useEffect(() => {
    if (open) ref.current?.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }, [open]);
  const s = c.scores;
  const reranked = !!r.stages.rerank;
  const moved = s.pre_rerank_rank !== undefined ? s.pre_rerank_rank - c.rank : 0;
  const cls = [
    "cand",
    c.sent_to_model ? "is-sent" : "",
    cites ? "is-cited" : "",
    focus ? "is-focus" : "",
    open ? "is-open" : "",
  ].join(" ");
  const cols = 3 + (reranked ? 1 : 0) + (compact ? 0 : +r.stages.dense + +r.stages.bm25 + +(r.stages.dense && r.stages.bm25));
  return (
    <>
      <tr
        ref={ref}
        className={cls}
        onClick={onToggle}
        onMouseEnter={() => onFocus(c.chunk_id)}
        onMouseLeave={() => onFocus(null)}
        tabIndex={0}
        onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && (e.preventDefault(), onToggle())}
        aria-expanded={open}
      >
        <td className="num rank">{c.rank}</td>
        {reranked && (
          <td className="num">
            <Move moved={moved} from={s.pre_rerank_rank} />
          </td>
        )}
        <td className="psg">
          <div className="psg-src">
            <b>{c.ticker}</b> FY{c.fiscal_year}
            <span className="muted"> · {where(c.item, c.page_start, c.page_end)}</span>
            {c.kind === "table" && <span className="tag">table</span>}
            {cites?.map((x) => (
              <span key={x.n} className="cite-n">
                {x.n}
              </span>
            ))}
          </div>
          <div className="psg-head">{c.heading || firstLine(c.text)}</div>
        </td>
        {!compact && r.stages.dense && <td className="num mono">{s.dense_rank ?? "–"}</td>}
        {!compact && r.stages.bm25 && <td className="num mono">{s.bm25_rank ?? "–"}</td>}
        {!compact && r.stages.dense && r.stages.bm25 && <td className="num mono">{num(s.rrf, 4)}</td>}
        <td className="num mono score">
          <ScoreBar value={reranked ? s.rerank : s.dense} reranked={reranked} />
        </td>
      </tr>
      {open && (
        <tr className="cand-body">
          <td colSpan={cols}>
            <Passage c={c} cites={cites} />
          </td>
        </tr>
      )}
    </>
  );
}

function Move({ moved, from }: { moved: number; from?: number }) {
  if (from === undefined) return <span className="muted">–</span>;
  const title = `rank ${from} before rerank`;
  if (moved === 0) return <span className="move" title={title}>·</span>;
  return (
    <span className={`move ${moved > 0 ? "up" : "down"}`} title={title}>
      {moved > 0 ? "▲" : "▼"}
      {Math.abs(moved)}
    </span>
  );
}

function ScoreBar({ value, reranked }: { value?: number; reranked: boolean }) {
  if (value === undefined) return <>–</>;
  // Cross-encoder logits are roughly -11..+9 here; cosine similarities 0.6..0.9.
  const lo = reranked ? -11 : 0.6;
  const hi = reranked ? 9 : 0.9;
  const pct = Math.max(2, Math.min(100, ((value - lo) / (hi - lo)) * 100));
  return (
    <span className="scorebar" title={String(value)}>
      <span className="scorebar-fill" style={{ width: `${pct}%` }} />
      <span className="scorebar-val">{value.toFixed(2)}</span>
    </span>
  );
}

function Passage({ c, cites }: { c: Candidate; cites?: Citation[] }) {
  const marks = findRanges(c.text, (cites ?? []).map((x) => x.cited_text));
  return (
    <div className="passage">
      <div className="passage-text">
        <RichText text={c.text} marks={marks} />
      </div>
      <div className="passage-foot">
        <span className="muted">
          {companyLine(c)} · chunk {c.chunk_id}
        </span>
        <a href={c.url} target="_blank" rel="noreferrer">
          Open filing on sec.gov ↗
        </a>
      </div>
    </div>
  );
}

function Stages({ run, passages }: { run: Run; passages: number }) {
  const r = run.retrieval;
  const d = run.done;
  const t = r?.timings_ms ?? {};
  const gate =
    d?.abstain_reason === "weak_retrieval"
      ? { state: "stop", note: `${d.top_rerank?.toFixed(2)} < ${d.min_rerank}` }
      : r && !r.stages.rerank
        ? { state: "skip", note: "no rerank score" }
        : d
          ? { state: "ok", note: `${d.top_rerank?.toFixed(2)} ≥ ${d.min_rerank}` }
          : null;
  const genNote = d
    ? d.llm_calls
      ? `${d.llm_cached ? "cached" : ms(d.timings_ms.generate)}${d.abstained ? " · declined" : ` · ${d.citations.length} cites`}`
      : "not called"
    : run.status === "generating"
      ? "streaming…"
      : "";
  const items = [
    {
      name: "Scope",
      on: r ? r.stages.scope : true,
      note: r ? (r.stages.scope ? ms(t.scope) : "off") : "",
    },
    {
      name: r ? [r.stages.dense && "Dense", r.stages.bm25 && "BM25"].filter(Boolean).join(" + ") || "Retrieve" : "Retrieve",
      on: true,
      note: r ? `${ms(t.retrieve)}${r.stages.dense && r.stages.bm25 ? " · RRF" : ""}` : "",
    },
    { name: "Rerank", on: r ? !!r.stages.rerank : true, note: r ? (r.stages.rerank ? ms(t.rerank) : "off") : "" },
    { name: "Gate", on: gate?.state !== "skip", note: gate?.note ?? "", stop: gate?.state === "stop" },
    { name: `Top ${passages} → Claude`, on: !d || d.llm_calls > 0, note: genNote },
  ];
  return (
    <ol className="stages">
      {items.map((s) => (
        <li key={s.name} className={`${s.on ? "" : "is-off"} ${"stop" in s && s.stop ? "is-stop" : ""}`}>
          <span className="stage-name">{s.name}</span>
          <span className="stage-note">{s.note || " "}</span>
        </li>
      ))}
      {r?.retrieval_cached && <li className="stage-flag">retrieval cached</li>}
    </ol>
  );
}

function Scope({ r, totalFilings }: { r: Retrieval; totalFilings: number }) {
  const sc = r.scope;
  if (!r.stages.scope) {
    return (
      <p className="scope">
        <span className="scope-k">Scope</span> none: every chunk of all {totalFilings} filings is searched.
      </p>
    );
  }
  if (!sc.tickers.length) {
    return (
      <p className="scope">
        <span className="scope-k">Scope</span> no indexed company named, so all {totalFilings} filings are searched.
      </p>
    );
  }
  return (
    <p className="scope">
      <span className="scope-k">Scope</span>
      {sc.tickers.map((t) => (
        <span key={t} className="tag is-strong">
          {t}
        </span>
      ))}
      {sc.years.length > 0 && <span className="muted">years {sc.years.join(", ")} →</span>}
      <span>
        searching{" "}
        {sc.filings.map(([t, y], i) => (
          <span key={`${t}${y}`} className="mono">
            {i > 0 && ", "}
            {t} FY{y}
          </span>
        ))}
        {sc.latest_preferred && <span className="muted"> (no year given: latest report preferred)</span>}
      </span>
      {r.sub_searches > 1 && <span className="muted"> · {r.sub_searches} sub-searches</span>}
    </p>
  );
}

function firstLine(text: string): string {
  return text.split("\n").find((l) => l.trim())?.slice(0, 90) ?? "";
}

function companyLine(c: Candidate): string {
  return `${c.company} · ${where(c.item, c.page_start, c.page_end)}`;
}
