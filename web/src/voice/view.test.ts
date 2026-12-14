import { describe, expect, it } from "vitest";
import { micAction, pickExamples, sourceLabel, urlWithMode, voiceModeFromUrl } from "./view";

describe("sourceLabel", () => {
  it("formats ticker, fiscal year, item and page", () => {
    expect(sourceLabel({ ticker: "AAPL", fiscal_year: 2025, item: "Item 7", page: 41 })).toBe(
      "AAPL FY2025 · Item 7 · p. 41",
    );
  });
  it("drops a missing page", () => {
    expect(sourceLabel({ ticker: "V", fiscal_year: 2025, item: "Item 1A", page: 0 })).toBe("V FY2025 · Item 1A");
    expect(sourceLabel({ ticker: "V", fiscal_year: 2025, item: "Item 1A" })).toBe("V FY2025 · Item 1A");
  });
});

describe("pickExamples", () => {
  it("returns the first five unique questions", () => {
    expect(pickExamples(["a", "b", "a", "c", "d", "e", "f", "g"], 5)).toEqual(["a", "b", "c", "d", "e"]);
  });
  it("skips blanks and handles short lists", () => {
    expect(pickExamples(["a", " ", "a "], 5)).toEqual(["a"]);
    expect(pickExamples([], 5)).toEqual([]);
  });
});

describe("voiceModeFromUrl", () => {
  it("is true only for mode=voice", () => {
    expect(voiceModeFromUrl("?mode=voice")).toBe(true);
    expect(voiceModeFromUrl("?q=x&mode=voice")).toBe(true);
    expect(voiceModeFromUrl("?mode=text")).toBe(false);
    expect(voiceModeFromUrl("")).toBe(false);
  });
});

describe("micAction", () => {
  const phases = ["idle", "error", "listening", "thinking", "speaking", "unsupported"] as const;
  it("ends a Retell call whatever else is going on", () => {
    for (const phase of phases) {
      for (const retellTried of [false, true]) {
        expect(micAction({ inCall: true, phase, retellTried })).toBe("end-call");
      }
    }
  });
  it("stops the browser voice while it is busy", () => {
    for (const phase of ["listening", "thinking", "speaking"] as const) {
      for (const retellTried of [false, true]) {
        expect(micAction({ inCall: false, phase, retellTried })).toBe("stop-browser");
      }
    }
  });
  it("begins a Retell call from rest before Retell has fallen back", () => {
    expect(micAction({ inCall: false, phase: "idle", retellTried: false })).toBe("begin");
    expect(micAction({ inCall: false, phase: "error", retellTried: false })).toBe("begin");
  });
  it("starts the browser voice from rest after Retell fell back", () => {
    expect(micAction({ inCall: false, phase: "idle", retellTried: true })).toBe("start-browser");
    expect(micAction({ inCall: false, phase: "error", retellTried: true })).toBe("start-browser");
  });
  it("still begins a Retell call in an unsupported browser, until Retell falls back", () => {
    expect(micAction({ inCall: false, phase: "unsupported", retellTried: false })).toBe("begin");
    expect(micAction({ inCall: false, phase: "unsupported", retellTried: true })).toBe("none");
  });
});

describe("urlWithMode", () => {
  it("sets mode and keeps other parameters", () => {
    expect(urlWithMode("?q=x&v=dense", true)).toBe("?q=x&v=dense&mode=voice");
    expect(urlWithMode("", true)).toBe("?mode=voice");
  });
  it("removes mode and keeps other parameters", () => {
    expect(urlWithMode("?q=x&mode=voice", false)).toBe("?q=x");
    expect(urlWithMode("?mode=voice", false)).toBe("?");
  });
});
