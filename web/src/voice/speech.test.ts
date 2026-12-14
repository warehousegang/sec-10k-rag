import { describe, expect, it } from "vitest";
import { pickVoice, speechSupport, splitForSpeech } from "./speech";

const v = (name: string, lang: string) => ({ name, lang }) as SpeechSynthesisVoice;

describe("speechSupport", () => {
  it("detects SpeechRecognition and speechSynthesis", () => {
    expect(speechSupport({ SpeechRecognition: function () {}, speechSynthesis: {} } as never)).toEqual({
      recognize: true,
      speak: true,
    });
  });
  it("detects the webkit-prefixed recognizer", () => {
    expect(speechSupport({ webkitSpeechRecognition: function () {} } as never)).toEqual({
      recognize: true,
      speak: false,
    });
  });
  it("reports nothing on a bare window", () => {
    expect(speechSupport({} as never)).toEqual({ recognize: false, speak: false });
  });
});

describe("pickVoice", () => {
  it("returns null for an empty list", () => {
    expect(pickVoice([])).toBeNull();
  });
  it("prefers en-US Natural/Neural/Google US English/Samantha voices", () => {
    for (const name of ["Aria Natural", "Jenny Neural", "Google US English", "Samantha"]) {
      const best = v(name, "en-US");
      expect(pickVoice([v("Plain", "en-US"), v("Brit", "en-GB"), best])).toBe(best);
    }
  });
  it("ignores a Natural voice that is not en-US", () => {
    const plain = v("Plain", "en-US");
    expect(pickVoice([v("Ryan Natural", "en-GB"), plain])).toBe(plain);
  });
  it("falls back to any en-US voice", () => {
    const us = v("Plain", "en-US");
    expect(pickVoice([v("Amelie", "fr-FR"), v("Brit", "en-GB"), us])).toBe(us);
  });
  it("falls back to any en-* voice", () => {
    const gb = v("Brit", "en-GB");
    expect(pickVoice([v("Amelie", "fr-FR"), gb])).toBe(gb);
  });
  it("returns null when nothing is English", () => {
    expect(pickVoice([v("Amelie", "fr-FR")])).toBeNull();
  });
});

describe("splitForSpeech", () => {
  it("returns nothing for blank text and one chunk for short text", () => {
    expect(splitForSpeech("  ")).toEqual([]);
    expect(splitForSpeech("Hello there.")).toEqual(["Hello there."]);
  });
  it("splits a 600-character paragraph at sentence ends", () => {
    const sentence = "Revenue grew because demand was strong across every segment we serve today."; // 75
    const text = Array(8).fill(sentence).join(" ");
    expect(text.length).toBeGreaterThan(590);
    const chunks = splitForSpeech(text);
    expect(chunks.length).toBeGreaterThan(2);
    for (const c of chunks) {
      expect(c.length).toBeLessThanOrEqual(200);
      expect(c.endsWith(".")).toBe(true);
    }
    expect(chunks.join(" ")).toBe(text);
  });
  it("splits one 300-character sentence at a comma", () => {
    const clause = "the company reported higher operating costs from supply chain pressure"; // 70
    const text = Array(4).fill(clause).join(", ") + "."; // ~285
    expect(text.length).toBeGreaterThan(250);
    const chunks = splitForSpeech(text);
    expect(chunks.length).toBeGreaterThan(1);
    for (const c of chunks.slice(0, -1)) {
      expect(c.length).toBeLessThanOrEqual(200);
      expect(c.endsWith(",")).toBe(true);
    }
    expect(chunks.join(" ")).toBe(text);
  });
  it("never splits mid-word when there is no punctuation", () => {
    const text = Array(60).fill("alpha").join(" ");
    const chunks = splitForSpeech(text);
    for (const c of chunks) {
      expect(c.length).toBeLessThanOrEqual(200);
      expect(c.split(" ").every((w) => w === "alpha")).toBe(true);
    }
  });
});
