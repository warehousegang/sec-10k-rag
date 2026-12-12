import { useMemo, useState } from "react";
import type { Company, Config } from "./api";

const PER_GROUP = 4;

function shuffled<T>(items: T[]): T[] {
  const out = [...items];
  for (let i = out.length - 1; i > 0; i--) {
    const j = Math.floor(Math.random() * (i + 1));
    [out[i], out[j]] = [out[j], out[i]];
  }
  return out;
}

/** Featured examples first (a curated first impression), then a random fill. */
function pick(questions: string[], featured: string[], n: number, fresh: boolean): string[] {
  if (fresh) return shuffled(questions).slice(0, n);
  const first = featured.filter((q) => questions.includes(q));
  return [...first, ...shuffled(questions.filter((q) => !first.includes(q)))].slice(0, n);
}

function allQuestions(config: Config): string[] {
  return config.example_groups.flatMap((g) => g.questions);
}

export function surprise(config: Config, current?: string): string {
  const pool = allQuestions(config).filter((q) => q !== current);
  return pool[Math.floor(Math.random() * pool.length)];
}

/** Tabbed example questions on the start page: one tab per kind of question. */
export function ExamplePicker({ config, onAsk }: { config: Config; onAsk: (q: string) => void }) {
  const groups = config.example_groups.filter((g) => g.questions.length > 0);
  const [active, setActive] = useState(groups[0]?.id);
  const [round, setRound] = useState(0);
  const group = groups.find((g) => g.id === active) ?? groups[0];
  const shown = useMemo(
    () => (group ? pick(group.questions, config.examples, PER_GROUP, round > 0) : []),
    [group, config.examples, round],
  );
  if (!group) return null;
  const total = allQuestions(config).length;

  return (
    <div className="picker-examples">
      <div className="picker-head">
        <div className="tabs" role="tablist" aria-label="Kinds of question">
          {groups.map((g) => (
            <button
              key={g.id}
              role="tab"
              aria-selected={g.id === group.id}
              className={g.id === group.id ? "tab is-active" : "tab"}
              onClick={() => {
                setActive(g.id);
                setRound(0);
              }}
            >
              {g.label}
              <span className="tab-n">{g.questions.length}</span>
            </button>
          ))}
        </div>
        <div className="picker-actions">
          <button className="ghost-btn" onClick={() => setRound(round + 1)} title="Show other questions of this kind">
            ↻ Shuffle
          </button>
          <button className="ghost-btn is-accent" onClick={() => onAsk(surprise(config))} title={`Ask one of ${total} tested questions`}>
            Surprise me
          </button>
        </div>
      </div>
      <p className="picker-hint">{group.hint}</p>
      <div className="examples">
        {shown.map((q) => (
          <button key={q} onClick={() => onAsk(q)}>
            {q}
          </button>
        ))}
      </div>
      <p className="picker-note">
        {total} example questions, all from the evaluation sets and answered from cache, so they are instant and free.
        Your own questions work too.
      </p>
    </div>
  );
}

/** A compact row above an answer: a few other questions and a random one. */
export function InlineExamples({ config, current, onAsk }: { config: Config; current: string; onAsk: (q: string) => void }) {
  const shown = useMemo(() => shuffled(allQuestions(config).filter((q) => q !== current)).slice(0, 6), [config, current]);
  return (
    <div className="examples is-inline">
      <button className="is-surprise" onClick={() => onAsk(surprise(config, current))}>
        Surprise me
      </button>
      {shown.map((q) => (
        <button key={q} onClick={() => onAsk(q)}>
          {q}
        </button>
      ))}
    </div>
  );
}

const KEEP_UPPER = new Set(["AT&T", "IBM", "AMD", "UPS", "&"]);
const FIXES: Record<string, string> = {
  "Amazon Com": "Amazon.com",
  Mcdonalds: "McDonald's",
  Jpmorgan: "JPMorgan",
  Unitedhealth: "UnitedHealth",
  Nvidia: "NVIDIA",
  Pepsico: "PepsiCo",
  " Of ": " of ",
};

/** EDGAR has many names in capitals ("COCA COLA CO"); show words like that in title case. */
function displayName(name: string): string {
  let out = name
    .split(" ")
    .map((w) => (w.length > 1 && w === w.toUpperCase() && !KEEP_UPPER.has(w) ? w.charAt(0) + w.slice(1).toLowerCase() : w))
    .join(" ");
  for (const [from, to] of Object.entries(FIXES)) out = out.replace(from, to);
  return out;
}

function yearSpan(companies: Company[]): string {
  const years = companies.flatMap((c) => c.fiscal_years);
  return years.length ? `fiscal ${Math.min(...years)}–${Math.max(...years)}` : "";
}

/** What the index covers, so visitors know which companies and years to ask about. */
export function Coverage({ companies }: { companies: Company[] }) {
  const filings = companies.reduce((n, c) => n + c.fiscal_years.length, 0);
  return (
    <details className="coverage">
      <summary>
        What’s covered: <strong>{companies.length} companies</strong>, {yearSpan(companies)}, {filings} annual
        reports
      </summary>
      <ul className="company-list">
        {companies.map((c) => (
          <li key={c.ticker}>
            <span className="ticker">{c.ticker}</span>
            <span className="company-name" title={c.name}>{displayName(c.name)}</span>
            <span className="years">{c.fiscal_years.map((y) => `FY${String(y).slice(2)}`).join(" ")}</span>
          </li>
        ))}
      </ul>
    </details>
  );
}
