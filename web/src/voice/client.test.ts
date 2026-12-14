import { afterEach, describe, expect, it, vi } from "vitest";
import { askVoice } from "./client";

function fakeFetch(impl: (url: string, init: RequestInit) => Promise<Response> | Response) {
  vi.stubGlobal("fetch", vi.fn(impl));
}
const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });

afterEach(() => vi.unstubAllGlobals());

describe("askVoice", () => {
  it("200: POSTs the question and returns the typed response", async () => {
    const body = { spoken: "Apple earned a lot.", text: "Apple earned a lot [1].", citations: [], abstained: false };
    let seen: { url: string; init: RequestInit } | undefined;
    fakeFetch((url, init) => {
      seen = { url, init };
      return json(200, body);
    });
    const r = await askVoice("How much?", new AbortController().signal);
    expect(r).toEqual({ ok: true, response: body });
    expect(seen?.url).toBe("/api/voice/ask");
    expect(seen?.init.method).toBe("POST");
    expect(JSON.parse(seen?.init.body as string)).toEqual({ question: "How much?" });
  });

  it.each([
    [429, "limit"],
    [503, "busy"],
    [422, "invalid"],
  ] as const)("%i maps to %s using the server's spoken text", async (status, kind) => {
    fakeFetch(() => json(status, { spoken: "Server words." }));
    const r = await askVoice("q", new AbortController().signal);
    expect(r).toEqual({ ok: false, error: { kind, spoken: "Server words." } });
  });

  it("uses a default spoken message when the server sends none", async () => {
    fakeFetch(() => new Response("oops", { status: 429 }));
    const r = await askVoice("q", new AbortController().signal);
    expect(r.ok).toBe(false);
    if (!r.ok) {
      expect(r.error.kind).toBe("limit");
      expect(r.error.spoken.length).toBeGreaterThan(0);
    }
  });

  it("network error maps to network", async () => {
    fakeFetch(() => Promise.reject(new TypeError("Failed to fetch")));
    const r = await askVoice("q", new AbortController().signal);
    expect(r.ok).toBe(false);
    if (!r.ok) {
      expect(r.error.kind).toBe("network");
      expect(r.error.spoken.length).toBeGreaterThan(0);
    }
  });

  it("an aborted request rejects with AbortError", async () => {
    fakeFetch(
      (_url, init) =>
        new Promise((_res, rej) => {
          init.signal?.addEventListener("abort", () => rej(new DOMException("Aborted", "AbortError")));
        }),
    );
    const ac = new AbortController();
    const p = askVoice("q", ac.signal);
    ac.abort();
    await expect(p).rejects.toMatchObject({ name: "AbortError" });
  });
});
