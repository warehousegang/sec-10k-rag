import { describe, expect, it } from "vitest";
import { pickExamples, sourceLabel, urlWithMode, voiceModeFromUrl } from "./view";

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
