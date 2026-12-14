import { describe, expect, it } from "vitest";
import { pickVoice, speechSupport, splitForSpeech } from "./speech";

const v = (name: string, lang: string) => ({ name, lang }) as SpeechSynthesisVoice;

describe("speechSupport", () => {
  it("detects SpeechRecognition, webkitSpeechRecognition and speechSynthesis", () => {
    expect(speechSupport({ SpeechRecognition: function () {}, speechSynthesis: {} } as never)).toEqual({
      recognize: true,
      speak: true,
    });
    expect(speechSupport({ webkitSpeechRecognition: function () {} } as never)).toEqual({
      recognize: true,
      speak: false,
    });
    expect(speechSupport({} as never)).toEqual({ recognize: false, speak: false });
  });
});

describe("pickVoice", () => {
  it("returns null for an empty list", () => {
    expect(pickVoice([])).toBeNull();
  });
  it("prefers en-US Natural/Neural/Google US English/Samantha over plain en-US", () => {
    const plain = v("Alex", "en-US");
    for (const name of ["Aria Natural", "Jenny Neural", "Google US English", "Samantha"]) {
      const best = v(name, "en-US");
      expect(pickVoice([v("Fred", "en-GB"), plain, best])).toBe(best);
    }
  });
  it("falls back to any en-US voice, then any en-*, then null", () => {
    const us = v("Alex", "en-US");
    const gb = v("Daniel", "en-GB");
    expect(pickVoice([v("Amelie", "fr-FR"), gb, us])).toBe(us);
    expect(pickVoice([v("Amelie", "fr-FR"), gb])).toBe(gb);
    expect(pickVoice([v("Amelie", "fr-FR")])).toBeNull();
  });
  it("does not prefer a Natural voice in another language", () => {
    const us = v("Alex", "en-US");
    expect(pickVoice([v("Natural FR", "fr-FR"), us])).toBe(us);
  });
});

describe("splitForSpeech", () => {
  it("splits a 600-character paragraph into chunks of at most 200 at sentence ends", () => {
    const s = "Apple reported strong results this quarter across all of its segments and regions worldwide today.";
    const text = [s, s, s, s, s, s].join(" ");
    expect(text.length).toBeGreaterThan(550);
    const chunks = splitForSpeech(text);
    expect(chunks.length).toBeGreaterThan(2);
    for (const c of chunks) {
      expect(c.length).toBeLessThanOrEqual(200);
      expect(c.endsWith(".")).toBe(true);
    }
    expect(chunks.join(" ")).toBe(text);
  });
  it("splits one 300-character sentence at a comma", () => {
    const part = "revenue grew in the americas region by a wide margin";
    const text = `${[part, part, part, part, part].join(", ")}.`;
    expect(text.length).toBeGreaterThan(250);
    const chunks = splitForSpeech(text);
    expect(chunks.length).toBeGreaterThan(1);
    for (const c of chunks) expect(c.length).toBeLessThanOrEqual(200);
    expect(chunks[0].endsWith(",")).toBe(true);
    expect(chunks.join(" ")).toBe(text);
  });
  it("never splits mid-word when there is no punctuation", () => {
    const text = Array(80).fill("margin").join(" ");
    const chunks = splitForSpeech(text);
    expect(chunks.length).toBeGreaterThan(1);
    for (const c of chunks) {
      expect(c.length).toBeLessThanOrEqual(200);
      expect(c.split(" ").every((w) => w === "margin")).toBe(true);
    }
  });
  it("keeps 'Revenue was $3.5 billion.' as one chunk", () => {
    expect(splitForSpeech("Revenue was $3.5 billion.")).toEqual(["Revenue was $3.5 billion."]);
  });
  it("splits only at real sentence ends, not inside 2.5", () => {
    expect(splitForSpeech("Margins rose 2.5 points. Costs fell.")).toEqual(["Margins rose 2.5 points.", "Costs fell."]);
  });
  it("never breaks a number, even in a long sentence", () => {
    const text = `${"Revenue was $3.5 billion and ".repeat(12)}done.`;
    const chunks = splitForSpeech(text);
    expect(chunks.length).toBeGreaterThan(1);
    for (const c of chunks) {
      expect(c.length).toBeLessThanOrEqual(200);
      expect(c).not.toMatch(/\d\.\s+\d/);
    }
    expect(chunks.join(" ")).toBe(text);
  });
  it("returns [] for blank text", () => {
    expect(splitForSpeech("  ")).toEqual([]);
  });
});
