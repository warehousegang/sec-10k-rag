import { useEffect, useReducer } from "react";
import { ask, type Done, type Retrieval, type Segment } from "./api";

export interface Run {
  status: "idle" | "retrieving" | "generating" | "done" | "error";
  retrieval?: Retrieval;
  segments: Segment[]; // finished spans, with their citations
  partial: string; // text of the span still streaming
  done?: Done;
  error?: string;
  startedAt?: number;
  firstTokenMs?: number;
}

type Action =
  | { type: "start" }
  | { type: "retrieval"; data: Retrieval }
  | { type: "delta"; text: string }
  | { type: "segment"; data: Segment }
  | { type: "done"; data: Done }
  | { type: "error"; message: string };

const idle: Run = { status: "idle", segments: [], partial: "" };

function reducer(run: Run, a: Action): Run {
  switch (a.type) {
    case "start":
      return { ...idle, status: "retrieving", startedAt: performance.now() };
    case "retrieval":
      return { ...run, status: "generating", retrieval: a.data };
    case "delta":
      return {
        ...run,
        partial: run.partial + a.text,
        firstTokenMs: run.firstTokenMs ?? performance.now() - (run.startedAt ?? 0),
      };
    case "segment":
      return { ...run, segments: [...run.segments, a.data], partial: "" };
    case "done":
      return { ...run, status: "done", done: a.data, partial: "" };
    case "error":
      return { ...run, status: "error", error: a.message };
  }
}

/** Runs one question through one pipeline variant; re-runs when either changes. */
export function useAsk(question: string, variant: string, nonce: number): Run {
  const [run, dispatch] = useReducer(reducer, idle);
  useEffect(() => {
    if (!question) return;
    const controller = new AbortController();
    dispatch({ type: "start" });
    (async () => {
      try {
        for await (const e of ask(question, variant, controller.signal)) {
          if (e.event === "retrieval") dispatch({ type: "retrieval", data: e.data });
          else if (e.event === "delta") dispatch({ type: "delta", text: e.data.text });
          else if (e.event === "segment") dispatch({ type: "segment", data: e.data });
          else if (e.event === "done") dispatch({ type: "done", data: e.data });
          else if (e.event === "error") dispatch({ type: "error", message: e.data.message });
        }
      } catch (err) {
        if (!controller.signal.aborted) dispatch({ type: "error", message: String((err as Error).message ?? err) });
      }
    })();
    return () => controller.abort();
  }, [question, variant, nonce]);
  return run;
}
