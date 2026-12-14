import { useEffect, useState } from "react";
import { Answer } from "./Answer";
import { Coverage, ExamplePicker, InlineExamples } from "./Examples";
import { fetchConfig, type Config } from "./api";
import { Trace } from "./Trace";
import { useAsk } from "./useAsk";
import { VoiceMode } from "./voice/VoiceMode";

const REPO = "https://github.com/warehousegang/sec-10k-rag";
const BASELINE = "dense";

interface Query {
  q: string;
  variants: [string, string];
  compare: boolean;
  nonce: number;
}

function readUrl(fallback: string): Query {
  const p = new URLSearchParams(location.search);
  return {
    q: p.get("q") ?? "",
    variants: [p.get("v") ?? fallback, p.get("v2") ?? BASELINE],
    compare: p.get("compare") === "1",
    nonce: 0,
  };
}

function writeUrl(query: Query) {
  const p = new URLSearchParams(location.search);
  p.set("q", query.q);
  p.set("v", query.variants[0]);
  if (query.compare) {
    p.set("compare", "1");
    p.set("v2", query.variants[1]);
  } else {
    p.delete("compare");
    p.delete("v2");
  }
  history.replaceState(null, "", `?${p}`);
}

export function App() {
  const [config, setConfig] = useState<Config | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  useEffect(() => {
    fetchConfig().then(setConfig, (e) => setLoadError(String(e.message ?? e)));
  }, []);
  const embed = new URLSearchParams(location.search).get("embed") === "1";
  const [voice, setVoice] = useState(() => new URLSearchParams(location.search).get("mode") === "voice");
  const setMode = (on: boolean) => {
    const p = new URLSearchParams(location.search);
    if (on) p.set("mode", "voice");
    else p.delete("mode");
    history.replaceState(null, "", p.size ? `?${p}` : location.pathname);
    setVoice(on);
  };

  return (
    <div className={embed ? "page is-embed" : "page"}>
      {!embed && <Header onTalk={() => setMode(true)} />}
      {loadError && <p className="callout is-error">The demo backend is unreachable ({loadError}).</p>}
      {config && voice && <VoiceMode config={config} onExit={() => setMode(false)} />}
      {config && !voice && <Demo config={config} embed={embed} />}
      {!embed && <Footer config={config} />}
    </div>
  );
}

function Header({ onTalk }: { onTalk: () => void }) {
  return (
    <header className="hero">
      <div className="kicker">Retrieval-augmented generation, with the work shown</div>
      <h1>Ask the 10-Ks</h1>
      <p className="lede">
        Questions answered from 150 SEC annual reports of 50 large US companies. Every claim links to the sentence it
        came from, the system declines when the filings don’t hold the answer, and the trace beside it shows how the
        passages were found.
      </p>
      <button type="button" className="talk-btn" onClick={onTalk}>
        Talk to it
      </button>
    </header>
  );
}

function Demo({ config, embed }: { config: Config; embed: boolean }) {
  const [query, setQuery] = useState<Query>(() => readUrl(config.default_variant));
  const [draft, setDraft] = useState(query.q);

  const submit = (q: string, patch: Partial<Query> = {}) => {
    const text = q.trim();
    if (text.length < 3) return;
    setDraft(text);
    const next = { ...query, ...patch, q: text, nonce: query.nonce + 1 };
    setQuery(next);
    writeUrl(next);
  };
  const setVariant = (i: 0 | 1, v: string) => {
    const variants: [string, string] = [...query.variants];
    variants[i] = v;
    const next = { ...query, variants };
    setQuery(next);
    if (next.q) writeUrl(next);
  };
  const setCompare = (compare: boolean) => {
    const next = { ...query, compare };
    setQuery(next);
    if (next.q) writeUrl(next);
  };

  return (
    <main>
      <form
        className="ask"
        onSubmit={(e) => {
          e.preventDefault();
          submit(draft);
        }}
      >
        <input
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          placeholder="Ask about revenue, headcount, backlog, risks… e.g. “What drove Visa’s operating expenses in fiscal 2025?”"
          maxLength={500}
          aria-label="Question"
          autoFocus={!embed}
        />
        <button type="submit" disabled={draft.trim().length < 3}>
          Ask
        </button>
      </form>
      <p className="ask-hint">
        Works best with a company (or two to compare), a fiscal year, and something a 10-K reports: revenue,
        headcount, backlog, segments, risk factors.
      </p>

      <div className="controls">
        <VariantPicker config={config} value={query.variants[0]} onChange={(v) => setVariant(0, v)} />
        <label className="toggle">
          <input type="checkbox" checked={query.compare} onChange={(e) => setCompare(e.target.checked)} />
          <span className="toggle-track" aria-hidden />
          Compare with
        </label>
        <VariantPicker
          config={config}
          value={query.variants[1]}
          onChange={(v) => setVariant(1, v)}
          disabled={!query.compare}
        />
      </div>

      {!query.q && <Intro config={config} onAsk={(q) => submit(q)} />}
      {query.q && (
        <>
          <InlineExamples config={config} current={query.q} onAsk={(q) => submit(q)} />
          {query.compare ? (
            <div className="compare">
              {query.variants.map((v, i) => (
                <RunView key={i} config={config} q={query.q} variant={v} nonce={query.nonce} compact onAsk={submit} />
              ))}
            </div>
          ) : (
            <RunView config={config} q={query.q} variant={query.variants[0]} nonce={query.nonce} onAsk={submit} />
          )}
        </>
      )}
    </main>
  );
}

function VariantPicker(props: { config: Config; value: string; onChange: (v: string) => void; disabled?: boolean }) {
  const { config, value, onChange, disabled } = props;
  const current = config.variants.find((v) => v.id === value);
  return (
    <label className={`picker${disabled ? " is-disabled" : ""}`} title={current?.summary}>
      <select value={value} onChange={(e) => onChange(e.target.value)} disabled={disabled}>
        {config.variants.map((v) => (
          <option key={v.id} value={v.id}>
            {v.label} · recall@10 {v.recall_at_10.toFixed(2)}
          </option>
        ))}
      </select>
    </label>
  );
}

interface RunProps {
  config: Config;
  q: string;
  variant: string;
  nonce: number;
  compact?: boolean;
  onAsk: (q: string) => void;
}

function RunView({ config, q, variant, nonce, compact, onAsk }: RunProps) {
  const run = useAsk(q, variant, nonce);
  const [focus, setFocus] = useState<number | null>(null);
  const [open, setOpen] = useState<number | null>(null);
  useEffect(() => setOpen(null), [q, variant, nonce]);
  const v = config.variants.find((x) => x.id === variant);
  const totalFilings = config.companies.reduce((n, c) => n + c.fiscal_years.length, 0);

  return (
    <section className={compact ? "run is-compact" : "run"}>
      <div className="run-answer">
        <div className="panel-label">
          <span>Answer</span>
          {compact && v && <span className="variant-badge">{v.label}</span>}
        </div>
        <h2 className="question">{q}</h2>
        <Answer
          run={run}
          passages={config.passages}
          focus={focus}
          onFocus={setFocus}
          onOpen={setOpen}
          onAsk={onAsk}
        />
      </div>
      <div className="run-trace">
        <div className="panel-label">
          <span>Retrieval trace</span>
          {v && <span className="muted" title={v.summary}>{run.retrieval?.retriever ?? v.label}</span>}
        </div>
        <Trace
          run={run}
          passages={config.passages}
          totalFilings={totalFilings}
          focus={focus}
          onFocus={setFocus}
          open={open}
          onOpen={setOpen}
          compact={compact}
        />
      </div>
    </section>
  );
}

function Intro({ config, onAsk }: { config: Config; onAsk: (q: string) => void }) {
  return (
    <section className="intro">
      <ExamplePicker config={config} onAsk={onAsk} />

      <div className="facts">
        <div>
          <div className="fact-n">0.55 → 0.75</div>
          <div className="fact-k">recall@10, dense baseline to full pipeline</div>
          <p>Scope filters from the question, BM25 + embeddings fused with RRF, and a cross-encoder rerank, each measured on 61 golden questions.</p>
        </div>
        <div>
          <div className="fact-n">32 / 32</div>
          <div className="fact-k">unanswerable questions declined</div>
          <p>A reranker-score gate and an instruction to say “I don’t know” instead of answering from a neighbouring year or company.</p>
        </div>
        <div>
          <div className="fact-n">≈ 99%</div>
          <div className="fact-k">of claims supported by their passages</div>
          <p>Citations come from the Messages API’s document citations, so each one quotes text that is really in the filing.</p>
        </div>
      </div>

      <Coverage companies={config.companies} />
    </section>
  );
}

function Footer({ config }: { config: Config | null }) {
  return (
    <footer className="footer">
      <span>
        Built by Thomas · answers by {config?.answer_model ?? "Claude"} · embeddings snowflake-arctic-embed-xs ·
        Postgres + pgvector
      </span>
      <span>
        <a href={REPO} target="_blank" rel="noreferrer">
          Source and evaluation ↗
        </a>
      </span>
    </footer>
  );
}
