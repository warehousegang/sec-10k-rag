import { Fragment, useState } from "react";
import type { Config } from "../api";
import type { VoiceAnswer } from "./client";
import { micLabel, statusLine } from "./state";
import { useVoice } from "./useVoice";
import "./voice.css";

const EXAMPLE_COUNT = 5;

/** The full answer text with [n] markers turned into links to the filings. */
function AnswerText({ answer }: { answer: VoiceAnswer }) {
  const parts = answer.text.split(/(\[\d+\])/);
  return (
    <p className="voice-answer-text">
      {parts.map((part, i) => {
        const m = /^\[(\d+)\]$/.exec(part);
        const c = m && answer.citations.find((x) => x.n === Number(m[1]));
        if (!c) return <Fragment key={i}>{part}</Fragment>;
        return (
          <a
            key={i}
            className="cite-n"
            href={c.url}
            target="_blank"
            rel="noreferrer"
            title={`${c.ticker} FY${c.fiscal_year}, ${c.item}, page ${c.page}`}
          >
            {c.n}
          </a>
        );
      })}
    </p>
  );
}

export function VoiceMode({ config, onExit }: { config: Config; onExit: () => void }) {
  const { state, support, tap, ask, stop } = useVoice();
  const [draft, setDraft] = useState("");
  const busy = state.status === "thinking";
  const active = state.status === "listening" || busy || state.status === "speaking";
  const line = statusLine(state);
  const showExamples = !state.answer && !active && state.status !== "error";

  return (
    <main className="voice">
      <div className="voice-top">
        <h2 className="voice-title">Talk to the 10-Ks</h2>
        <button type="button" className="voice-link" onClick={onExit}>
          Type instead
        </button>
      </div>

      {state.textOnly ? (
        <form
          className="voice-text"
          onSubmit={(e) => {
            e.preventDefault();
            ask(draft);
            setDraft("");
          }}
        >
          <input
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            maxLength={500}
            aria-label="Question"
            placeholder="Ask about a company’s 10-K…"
          />
          <button type="submit" disabled={busy || draft.trim().length < 3}>
            Ask
          </button>
          <p className="voice-note">
            Voice input works best in Chrome or Safari.
            {!support.speak && " This browser can’t read answers aloud, so they appear on screen."}
          </p>
        </form>
      ) : (
        <div className="voice-mic">
          <button
            type="button"
            className={`voice-mic-btn is-${state.status}`}
            onClick={tap}
            disabled={busy}
            aria-pressed={state.status === "listening"}
          >
            <span className="voice-mic-dot" aria-hidden />
            {micLabel(state)}
          </button>
        </div>
      )}

      <p className="voice-status" role="status" aria-live="polite">
        {line}
      </p>
      {state.status === "listening" && state.interim && <p className="voice-interim">{state.interim}</p>}

      {active && (
        <button type="button" className="voice-stop" onClick={stop}>
          Stop <kbd>Esc</kbd>
        </button>
      )}

      {state.status === "error" && state.error?.kind === "mic" && (
        <p className="callout is-error">
          {state.error.message}{" "}
          <button type="button" className="voice-link" onClick={onExit}>
            Type instead
          </button>
        </p>
      )}
      {state.status === "error" && state.error?.kind !== "mic" && (
        <p className="callout is-error voice-error">{state.error?.message}</p>
      )}

      {showExamples && (
        <section className="voice-examples" aria-label="Example questions">
          <div className="examples-label">Try asking</div>
          <div className="voice-chips">
            {config.examples.slice(0, EXAMPLE_COUNT).map((q) => (
              <button type="button" key={q} className="voice-chip" onClick={() => ask(q)}>
                {q}
              </button>
            ))}
          </div>
        </section>
      )}

      {state.answer && state.question && (
        <section className="voice-answer" aria-label="Answer">
          <h3 className="question">{state.question}</h3>
          <AnswerText answer={state.answer} />
          {state.answer.citations.length > 0 && (
            <ul className="voice-sources">
              {state.answer.citations.map((c) => (
                <li key={c.n}>
                  <a href={c.url} target="_blank" rel="noreferrer">
                    <span className="cite-n">{c.n}</span>
                    {c.ticker} FY{c.fiscal_year} · {c.item} · p. {c.page}
                  </a>
                </li>
              ))}
            </ul>
          )}
          {state.answer.suggestions.length > 0 && (
            <div className="voice-chips" aria-label="Follow-up questions">
              {state.answer.suggestions.map((q) => (
                <button type="button" key={q} className="voice-chip" onClick={() => ask(q)}>
                  {q}
                </button>
              ))}
            </div>
          )}
        </section>
      )}
    </main>
  );
}
