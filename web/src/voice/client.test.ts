import { afterEach, describe, expect, it, vi } from "vitest";
import { askVoice } from "./client";

const ok = {
  spoken: "Apple made 3.5 billion.",
  text: "Apple made $3.5 billion [1].",
  abstained: false,
  citations: [{ n: 1, ticker: "AAPL", fiscal_year: 2024, item: "7", page: 30, url: "http://x" }],
  suggestions: ["More?"],
  latency_ms: 900,
  cost_usd: 0.01,
};

function stub(impl: () => Promise<Response> | Response) {
  vi.stubGlobal(
    "fetch",
    vi.fn(async () => impl()),
  );
}
const json = (body: unknown, status: number) =>
  new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });
const sig = () => new AbortController().signal;

afterEach(() => vi.unstubAllGlobals());

describe("askVoice", () => {
  it("POSTs the question and returns the typed 200 response", async () => {
    stub(() => json(ok, 200));
    const r = await askVoice("How much?", sig());
    expect(r).toEqual(ok);
    const [url, init] = (fetch as ReturnType<typeof vi.fn>).mock.calls[0];
    expect(url).toBe("/api/voice/ask");
    expect(init.method).toBe("POST");
    expect(JSON.parse(init.body)).toEqual({ question: "How much?" });
  });
  it("maps 429 to limit, using the server's spoken text", async () => {
    stub(() => json({ spoken: "Daily limit hit." }, 429));
    expect(await askVoice("q", sig())).toEqual({ kind: "limit", spoken: "Daily limit hit." });
  });
  it("maps 503 to busy with a default message", async () => {
    stub(() => json({}, 503));
    const r = await askVoice("q", sig());
    expect(r).toMatchObject({ kind: "busy" });
    expect((r as { spoken: string }).spoken.length).toBeGreaterThan(5);
  });
  it("maps 422 to invalid", async () => {
    stub(() => json({ detail: [] }, 422));
    expect(await askVoice("q", sig())).toMatchObject({ kind: "invalid" });
  });
  it("maps 500, 502 and 504 to busy", async () => {
    for (const s of [500, 502, 504]) {
      stub(() => new Response("oops", { status: s }));
      expect(await askVoice("q", sig())).toMatchObject({ kind: "busy" });
    }
  });
  it("maps 404 and other 4xx to invalid", async () => {
    for (const s of [404, 400, 413]) {
      stub(() => new Response("nope", { status: s }));
      expect(await askVoice("q", sig())).toMatchObject({ kind: "invalid" });
    }
  });
  it("maps a 200 with invalid JSON to network", async () => {
    stub(() => new Response("<html>", { status: 200 }));
    expect(await askVoice("q", sig())).toMatchObject({ kind: "network" });
  });
  it("maps a network failure to network", async () => {
    stub(() => Promise.reject(new TypeError("Failed to fetch")));
    expect(await askVoice("q", sig())).toMatchObject({ kind: "network" });
  });
  it("rejects with AbortError when aborted, without mapping", async () => {
    const ctl = new AbortController();
    vi.stubGlobal(
      "fetch",
      vi.fn(
        (_u: string, init: RequestInit) =>
          new Promise((_res, rej) => {
            init.signal?.addEventListener("abort", () => rej(new DOMException("aborted", "AbortError")));
          }),
      ),
    );
    const p = askVoice("q", ctl.signal);
    ctl.abort();
    await expect(p).rejects.toMatchObject({ name: "AbortError" });
  });
});
