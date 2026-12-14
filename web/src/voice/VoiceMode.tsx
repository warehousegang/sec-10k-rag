import { useEffect, useState } from "react";
import "./voice.css";
import { micLabel, statusText } from "./state";
import { useVoice } from "./useVoice";
import { pickExamples, sourceLabel, urlWithMode } from "./view";

interface Props {
  examples: string[];
  onExit: () => void;
}

export function VoiceMode({ examples, onExit }: Props) {
  const [state, { start, stop, ask }] = useVoice();
  const [draft, setDraft] = useState("");

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") stop();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [stop]);

  const label = micLabel(state);
  const unsupported = state.phase === "unsupported";
  const answer = state.answer;
  const chips = answer ? answer.suggestions : state.question ? [] : pickExamples(examples, 5);

  return (
    <section className="voice">
      <button
        type="button"
        className="voice__mic"
        data-phase={state.phase}
        aria-label={label}
        disabled={unsupported}
        onClick={() => (label === "Ask" ? start() : stop())}
      >
        <svg viewBox="0 0 24 24" aria-hidden="true">
          <path d="M12 14a3 3 0 0 0 3-3V5a3 3 0 0 0-6 0v6a3 3 0 0 0 3 3Zm5-3a5 5 0 0 1-10 0H5a7 7 0 0 0 6 6.92V21h2v-3.08A7 7 0 0 0 19 11h-2Z" />
        </svg>
      </button>
      <p className="voice__status" aria-live="polite">
        {statusText(state)}
      </p>
      {state.phase === "listening" && state.transcript && <p className="voice__transcript">{state.transcript}</p>}
      {state.error && state.phase !== "idle" && <p className="voice__error">{state.error.spoken}</p>}
      {answer && (
        <>
          <p className="voice__answer">{answer.text}</p>
          {answer.citations.length > 0 && (
            <ul className="voice__sources">
              {answer.citations.map((c) => (
                <li key={`${c.n}-${c.url}`}>
                  <a className="voice__source" href={c.url} target="_blank" rel="noreferrer">
                    {sourceLabel(c)}
                  </a>
                </li>
              ))}
            </ul>
          )}
        </>
      )}
      {chips.length > 0 && (
        <ul className="voice__chips">
          {chips.map((q) => (
            <li key={q}>
              <button type="button" className="voice__chip" onClick={() => ask(q)}>
                {q}
              </button>
            </li>
          ))}
        </ul>
      )}
      {unsupported && (
        <form
          className="voice__fallback"
          onSubmit={(e) => {
            e.preventDefault();
            const q = draft.trim();
            if (q.length < 3) return;
            ask(q);
            setDraft("");
          }}
        >
          <input
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            aria-label="Your question"
            maxLength={500}
          />
          <button type="submit" disabled={draft.trim().length < 3}>
            Ask
          </button>
        </form>
      )}
      <a
        className="voice__type-instead"
        href={urlWithMode(location.search, false)}
        onClick={(e) => {
          e.preventDefault();
          onExit();
        }}
      >
        Type instead
      </a>
    </section>
  );
}
