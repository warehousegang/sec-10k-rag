import { describe, expect, it } from "vitest";
import { type PrEvent, run, ticketFromBranch } from "./linear-done";

const KEY = "lin_api_SECRET_do_not_log_123";
const REPO = "warehousegang/factory-dashboard";

function event(over: { merged?: boolean; ref?: string; repo?: string; base?: string } = {}): PrEvent {
  return {
    repository: { full_name: REPO },
    pull_request: {
      number: 51,
      html_url: `https://github.com/${REPO}/pull/51`,
      merged: over.merged ?? true,
      base: { ref: over.base ?? "main" },
      head: { ref: over.ref ?? "fac-37-x", repo: { full_name: over.repo ?? REPO } },
    },
  };
}

type Call = { url: string; headers: Record<string, string>; query: string; variables: Record<string, unknown> };

// A fake Linear: issue FAC-37 in state `stateType`, team states Done (completed) and In Review.
function fakeLinear(opts: { stateType?: string; fail?: "http" | "graphql" } = {}) {
  const calls: Call[] = [];
  const fetchImpl = (async (url: string, init: RequestInit) => {
    const { query, variables } = JSON.parse(String(init.body));
    calls.push({ url, headers: init.headers as Record<string, string>, query, variables });
    if (opts.fail === "http") return new Response(`unauthorized ${KEY}`, { status: 401 });
    if (opts.fail === "graphql") return Response.json({ errors: [{ message: `bad key ${KEY}` }] });
    if (query.includes("issueUpdate")) return Response.json({ data: { issueUpdate: { success: true } } });
    if (query.includes("commentCreate")) return Response.json({ data: { commentCreate: { success: true } } });
    return Response.json({
      data: {
        issue: {
          id: "uuid-37",
          state: { type: opts.stateType ?? "started" },
          team: { states: { nodes: [{ id: "state-done" }] } },
        },
      },
    });
  }) as unknown as typeof fetch;
  return { calls, fetchImpl };
}

const quiet = { log: () => {} };

describe("ticketFromBranch", () => {
  it("maps fac-<number>-… to FAC-<number>, anything else to null", () => {
    expect(ticketFromBranch("fac-37-x")).toBe("FAC-37");
    expect(ticketFromBranch("fac-8-autofix-yml")).toBe("FAC-8");
    for (const ref of ["feature/x", "admin/fac-37-x", "fac-x-37", "FAC-37-x", "fac-37", "xfac-37-y"]) {
      expect(ticketFromBranch(ref), ref).toBeNull();
    }
  });
});

describe("run (FAC-42)", () => {
  it("1. fac-37-x merged: moves FAC-37 to Done and comments with the PR link", async () => {
    const { calls, fetchImpl } = fakeLinear();
    const result = await run(event(), { apiKey: KEY, fetchImpl, ...quiet });
    expect(result).toBe("FAC-37 moved to Done");
    expect(calls[0].variables).toEqual({ id: "FAC-37" });
    expect(calls[0].query).toMatch(/name: \{ eq: "Done" \}.*type: \{ eq: "completed" \}/s);
    const update = calls.find((c) => c.query.includes("issueUpdate"));
    expect(update?.variables).toEqual({ id: "FAC-37", stateId: "state-done" });
    const comment = calls.find((c) => c.query.includes("commentCreate"));
    expect(comment?.variables).toEqual({ id: "FAC-37", body: `Merged in PR #51: https://github.com/${REPO}/pull/51` });
  });

  it("2. the key goes only in the Authorization header, never in the URL or body", async () => {
    const { calls, fetchImpl } = fakeLinear();
    await run(event(), { apiKey: KEY, fetchImpl, ...quiet });
    expect(calls.length).toBe(3);
    for (const c of calls) {
      expect(c.url).toBe("https://api.linear.app/graphql");
      expect(c.headers.Authorization).toBe(KEY);
      expect(JSON.stringify({ q: c.query, v: c.variables })).not.toContain(KEY);
    }
  });

  it("3. feature/x merged: no Linear call", async () => {
    const { calls, fetchImpl } = fakeLinear();
    expect(await run(event({ ref: "feature/x" }), { apiKey: KEY, fetchImpl, ...quiet })).toMatch(/^skip/);
    expect(calls).toEqual([]);
  });

  it("4. fac-37-x closed without merging: no Linear call", async () => {
    const { calls, fetchImpl } = fakeLinear();
    expect(await run(event({ merged: false }), { apiKey: KEY, fetchImpl, ...quiet })).toMatch(/^skip/);
    expect(calls).toEqual([]);
  });

  it("5. a fork's fac-37-x, or a PR into another base: no Linear call", async () => {
    const { calls, fetchImpl } = fakeLinear();
    await run(event({ repo: "someone/factory-dashboard" }), { apiKey: KEY, fetchImpl, ...quiet });
    await run(event({ base: "release" }), { apiKey: KEY, fetchImpl, ...quiet });
    expect(calls).toEqual([]);
  });

  it("6. issue already completed or canceled: nothing changes, no comment", async () => {
    for (const stateType of ["completed", "canceled"]) {
      const { calls, fetchImpl } = fakeLinear({ stateType });
      expect(await run(event(), { apiKey: KEY, fetchImpl, ...quiet })).toBe(`FAC-37 already ${stateType}`);
      expect(calls.length, stateType).toBe(1);
    }
  });

  it("7. Linear API error (HTTP or GraphQL): fails with a clear message and no secret", async () => {
    for (const fail of ["http", "graphql"] as const) {
      const { fetchImpl } = fakeLinear({ fail });
      const err = await run(event(), { apiKey: KEY, fetchImpl, ...quiet }).catch((e: Error) => e);
      expect(err, fail).toBeInstanceOf(Error);
      expect((err as Error).message).toMatch(/^Linear API error/);
      expect((err as Error).message).not.toContain(KEY);
      expect((err as Error).message).not.toContain("SECRET");
    }
  });

  it("8. no Done state in the team: fails loudly, changes nothing", async () => {
    const { calls, fetchImpl } = fakeLinear();
    const empty = (async (url: string, init: RequestInit) => {
      const r = await fetchImpl(url, init);
      const json = await r.json();
      if (json.data?.issue) json.data.issue.team.states.nodes = [];
      return Response.json(json);
    }) as unknown as typeof fetch;
    await expect(run(event(), { apiKey: KEY, fetchImpl: empty, ...quiet })).rejects.toThrow(/no Done state/);
    expect(calls.length).toBe(1);
  });

  it("9. a missing key fails before any call", async () => {
    const { calls, fetchImpl } = fakeLinear();
    await expect(run(event(), { apiKey: "", fetchImpl, ...quiet })).rejects.toThrow(/LINEAR_API_KEY is not set/);
    expect(calls).toEqual([]);
  });
});
