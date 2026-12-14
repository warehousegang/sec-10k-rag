import { useEffect, useState } from "react";
import "./voice.css";
import { micLabel, statusText } from "./state";
import { useRetell } from "./useRetell";
import { useVoice } from "./useVoice";
import { micAction, pickExamples, promptList, sourceLabel, urlWithMode } from "./view";

const CALL_STATUS = {
  idle: "",
  connecting: "Connecting…",
  listening: "Listening",
  speaking: "Speaking",
  ended: "Call ended",
} as const;

interface Props {
  examples: string[];
  onExit: () => void;
}

export function VoiceMode({ examples, onExit }: Props) {
  const [state, { start, stop, ask }] = useVoice();
  // A failed call leaves its message up and hands over to the browser voice flow.
  const [call, callControls] = useRetell(start);
  const [draft, setDraft] = useState("");
  // Set once begin() has fallen back to the browser voice; until then Retell counts as possible.
  const [retellTried, setRetellTried] = useState(false);
  const inCall = call.phase !== "idle" && call.phase !== "ended";
  const callShown = inCall;

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      if (inCall) callControls.end();
      else stop();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [stop, inCall, callControls]);

  const label = micLabel(state);
  const unsupported = state.phase === "unsupported";
  const answer = callShown ? call.answer : (state.answer ?? call.answer);
  const prompts = promptList({
    inCall: callShown,
    answer: callShown ? call.answer : state.answer,
    examples: callShown || !state.question ? pickExamples(examples, 5) : [],
  });
  const action = micAction({ inCall, phase: state.phase, retellTried });
  const onMic = async () => {
    if (action === "end-call") callControls.end();
    else if (action === "stop-browser") stop();
    else if (action === "start-browser") start();
    else if (action === "begin" && (await callControls.begin()) === "browser") {
      setRetellTried(true);
      start();
    }
  };
  const micName = inCall ? "End call" : action === "begin" ? "Start call" : label;

  return (
    <section className="voice">
      <button
        type="button"
        className="voice__mic"
        data-phase={inCall ? (call.phase === "speaking" ? "speaking" : "listening") : state.phase}
        aria-label={micName}
        disabled={action === "none"}
        onClick={onMic}
      >
        <svg viewBox="0 0 24 24" aria-hidden="true">
          <path d="M12 14a3 3 0 0 0 3-3V5a3 3 0 0 0-6 0v6a3 3 0 0 0 3 3Zm5-3a5 5 0 0 1-10 0H5a7 7 0 0 0 6 6.92V21h2v-3.08A7 7 0 0 0 19 11h-2Z" />
        </svg>
      </button>
      <p className="voice__status" aria-live="polite">
        {callShown ? CALL_STATUS[call.phase] : statusText(state)}
        {call.secondsLeft !== null && inCall ? ` · ${call.secondsLeft}s left` : ""}
      </p>
      {inCall ? (
        <>
          {call.transcript && <p className="voice__transcript">{call.transcript}</p>}
          {call.needsPlayback && (
            <button type="button" className="voice__chip" onClick={() => callControls.resumeAudio()}>
              Tap to hear
            </button>
          )}
          <button type="button" className="voice__chip" onClick={() => callControls.end()}>
            End call
          </button>
        </>
      ) : null}
      {!callShown && state.phase === "listening" && state.transcript && (
        <p className="voice__transcript">{state.transcript}</p>
      )}
      {call.error && !inCall && <p className="voice__error">{call.error}</p>}
      {!callShown && state.error && state.phase !== "idle" && <p className="voice__error">{state.error.spoken}</p>}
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
      {prompts.items.length > 0 && (
        <>
          {prompts.heading && <p className="voice__status">{prompts.heading}</p>}
          <ul className="voice__chips">
            {prompts.items.map((q) =>
              prompts.tappable ? (
                <li key={q}>
                  <button type="button" className="voice__chip" onClick={() => ask(q)}>
                    {q}
                  </button>
                </li>
              ) : (
                <li key={q} className="voice__chip">
                  {q}
                </li>
              ),
            )}
          </ul>
        </>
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
