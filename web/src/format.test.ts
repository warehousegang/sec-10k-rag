import { describe, expect, it } from "vitest";
import { companyName, ms, num, usd, where } from "./format";

describe("format", () => {
  it("ms: milliseconds under a second, seconds with one decimal above, a dash when missing", () => {
    expect(ms(412.6)).toBe("413 ms");
    expect(ms(1500)).toBe("1.5 s");
    expect(ms(undefined)).toBe("–");
  });

  it("usd: $0 for zero, four decimals under a cent, three otherwise", () => {
    expect(usd(0)).toBe("$0");
    expect(usd(0.0042)).toBe("$0.0042");
    expect(usd(0.123)).toBe("$0.123");
  });

  it("companyName: title-cases EDGAR's upper-case names and leaves mixed case alone", () => {
    expect(companyName("CATERPILLAR INC")).toBe("Caterpillar Inc");
    expect(companyName("AT&T INC")).toBe("At&T Inc");
    expect(companyName("Apple Inc.")).toBe("Apple Inc.");
  });

  it("where: item and page, or a page range", () => {
    expect(where("7", 41)).toBe("Item 7 · p. 41");
    expect(where("1A", 12, 15)).toBe("Item 1A · pp. 12–15");
    expect(where("", 3, 3)).toBe("Report · p. 3");
  });

  it("num: fixed digits, a dash when missing", () => {
    expect(num(0.74567)).toBe("0.75");
    expect(num(undefined)).toBe("–");
  });
});
