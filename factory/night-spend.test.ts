import { mkdirSync, mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { type NightInput, capFrom, decide, listRuns, nightStart, runLogs, sinceNightStart, summary } from "./night-spend";

// 2 a.m. EST on Dec 13 2026 (07:00 UTC): inside the night.
const NIGHT = new Date("2026-12-13T07:00:00Z");

const input = (over: Partial<NightInput> = {}): NightInput => ({
  logs: [{ total_cost_usd: 1.2, status: "pr-opened" }],
  now: NIGHT,
  capUsd: 10,
  remaining: 3,
  ...over,
});

describe("decide (FAC-9)", () => {
  it("N1. logs totalling $10.40 return 'stop: cap reached'", () => {
    const logs = [
      { total_cost_usd: 4.1, status: "failed" },
      { total_cost_usd: 3.3, status: "timeout" },
      { total_cost_usd: 3.0, status: "autofix" },
    ];
    expect(decide(input({ logs }))).toMatchObject({ dispatch: false, reason: "stop: cap reached", spend: 10.4 });
  });

  it("N2. under the cap with agent-ready tickets left, at night: dispatch", () => {
    expect(decide(input())).toEqual({ dispatch: true, reason: "continue: under cap, 3 tickets left", spend: 1.7, prsOpened: 1 });
  });

  it("N3. the review check adds $0.50 per PR opened tonight; spend exactly at the cap stops", () => {
    const logs = [
      { total_cost_usd: 4.5, status: "pr-opened" },
      { total_cost_usd: 4.5, status: "pr-opened" },
    ];
    expect(decide(input({ logs }))).toMatchObject({ dispatch: false, reason: "stop: cap reached", spend: 10 });
  });

  it("N3b. an autofix push starts another review, so it adds $0.50 too; it is not a new PR", () => {
    const logs = [
      { total_cost_usd: 1, status: "pr-opened" },
      { total_cost_usd: 0.25, status: "fix-pushed" },
    ];
    expect(decide(input({ logs }))).toMatchObject({ spend: 2.25, prsOpened: 1 });
  });

  it("N4. a log with no cost (failed or timed-out agent) counts as $0", () => {
    expect(decide(input({ logs: [{ total_cost_usd: null, status: "failed" }] }))).toMatchObject({ dispatch: true, spend: 0 });
  });

  it("N5. no agent-ready tickets left: 'stop: queue empty'", () => {
    expect(decide(input({ remaining: 0 }))).toMatchObject({ dispatch: false, reason: "stop: queue empty" });
  });

  it("N6. after 6 a.m. Detroit (EST and EDT) it stops; 6 p.m. onward is night again", () => {
    expect(decide(input({ now: new Date("2026-12-13T11:00:00Z") })).reason).toBe("stop: after 6 a.m."); // 6:00 EST
    expect(decide(input({ now: new Date("2026-12-13T10:59:00Z") })).dispatch).toBe(true); // 5:59 EST
    expect(decide(input({ now: new Date("2026-07-13T10:00:00Z") })).reason).toBe("stop: after 6 a.m."); // 6:00 EDT
    expect(decide(input({ now: new Date("2026-07-13T09:59:00Z") })).dispatch).toBe(true); // 5:59 EDT
    expect(decide(input({ now: new Date("2026-12-13T22:59:00Z") })).reason).toBe("stop: after 6 a.m."); // 5:59 p.m. EST
    expect(decide(input({ now: new Date("2026-12-13T23:00:00Z") })).dispatch).toBe(true); // 6:00 p.m. EST
  });

  it("N7. the cap is checked before the queue: over the cap with tickets left still stops", () => {
    expect(decide(input({ logs: [{ total_cost_usd: 11, status: "failed" }], remaining: 9 })).reason).toBe("stop: cap reached");
  });
});

describe("nightStart / sinceNightStart", () => {
  it("N8. tonight starts at the most recent 6 p.m. America/Detroit, with daylight saving", () => {
    expect(nightStart(NIGHT).toISOString()).toBe("2026-12-12T23:00:00.000Z"); // 6 p.m. EST
    expect(nightStart(new Date("2026-07-13T07:00:00Z")).toISOString()).toBe("2026-07-12T22:00:00.000Z"); // 6 p.m. EDT
    expect(nightStart(new Date("2026-12-13T23:30:00Z")).toISOString()).toBe("2026-12-13T23:00:00.000Z"); // 6:30 p.m.
    // Night of the fall-back change: Nov 1 2026, 2 a.m. EDT -> 1 a.m. EST.
    expect(nightStart(new Date("2026-11-01T09:00:00Z")).toISOString()).toBe("2026-10-31T22:00:00.000Z");
  });

  it("N9. keeps only workflow runs created since tonight's start", () => {
    const runs = [
      { id: 1, createdAt: "2026-12-12T22:59:59Z" },
      { id: 2, createdAt: "2026-12-12T23:00:00Z" },
      { id: 3, createdAt: "2026-12-13T06:23:00Z" },
    ];
    expect(sinceNightStart(runs, NIGHT).map((r) => r.id)).toEqual([2, 3]);
  });
});

describe("capFrom", () => {
  it("N10. NIGHT_CAP_USD defaults to 5; an invalid value is an error, never a bigger cap", () => {
    expect(capFrom(undefined)).toBe(5);
    expect(capFrom("")).toBe(5);
    expect(capFrom("7.5")).toBe(7.5);
    for (const bad of ["abc", "-1", "0", "Infinity"]) expect(() => capFrom(bad), bad).toThrow(/NIGHT_CAP_USD/);
  });
});

describe("summary", () => {
  it("N11. the job summary shows tickets done tonight, spend so far and why it stopped", () => {
    const md = summary(decide(input({ logs: [{ total_cost_usd: 10.4, status: "pr-opened" }] })), 10);
    expect(md).toContain("| Tickets done tonight (PRs opened) | 1 |");
    expect(md).toContain("| Spend so far | $10.90 of $10.00 |");
    expect(md).toContain("| Decision | stop: cap reached |");
  });
});

describe("listRuns", () => {
  const notFound = () => {
    throw new Error("gh: Not Found (HTTP 404)");
  };

  it("N12. a workflow that doesn't exist yet (404, e.g. autofix.yml before FAC-8 lands) has no runs", () => {
    expect(listRuns("autofix.yml", notFound)).toEqual([]);
  });

  it("N13. parses one run per line; any other GitHub error still fails loudly", () => {
    const ok = () => '{"id":1,"createdAt":"2026-12-13T06:23:00Z"}\n{"id":2,"createdAt":"2026-12-13T07:00:00Z"}\n';
    expect(listRuns("nightly.yml", ok)).toEqual([{ id: 1, createdAt: "2026-12-13T06:23:00Z" }, { id: 2, createdAt: "2026-12-13T07:00:00Z" }]);
    expect(() => listRuns("nightly.yml", () => { throw new Error("gh: Server Error (HTTP 502)"); })).toThrow(/502/);
  });
});

describe("10K-6. runLogs", () => {
  it("a missing logs folder gives no logs instead of crashing", () => {
    expect(runLogs(join(tmpdir(), "night-spend-missing-folder-x9"))).toEqual([]);
  });

  it("reads run-log.json files in subfolders and skips unreadable ones", () => {
    const dir = mkdtempSync(join(tmpdir(), "night-logs-"));
    mkdirSync(join(dir, "a"));
    mkdirSync(join(dir, "b"));
    writeFileSync(join(dir, "a", "run-log.json"), JSON.stringify({ total_cost_usd: 0.4, status: "pr-opened" }));
    writeFileSync(join(dir, "b", "run-log.json"), "not json");
    writeFileSync(join(dir, "other.json"), JSON.stringify({ total_cost_usd: 9, status: "pr-opened" }));
    expect(runLogs(dir)).toEqual([{ total_cost_usd: 0.4, status: "pr-opened" }]);
  });
});
