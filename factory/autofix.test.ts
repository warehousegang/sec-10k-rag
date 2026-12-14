import { mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import {
  DEFAULT_DAILY_LIMIT,
  MAX_ROUNDS,
  countFixes,
  dailyLimitFrom,
  type ReviewComment,
  type Situation,
  decide,
  findingsText,
  main,
  mustFixFindings,
  roundsSoFar,
} from "./autofix";

const REPO = "warehousegang/sec-10k-rag";
const START = "2026-12-14T00:10:00Z";
const LINEAR_KEY = "lin_api_SECRET_do_not_log_456";
const GH_TOKEN = "ghs_SECRET_do_not_log_789";

const comment = (body: string, over: Partial<ReviewComment> = {}): ReviewComment => ({
  body,
  path: "src/tenk/voice.py",
  line: 77,
  created_at: "2026-12-14T00:12:00Z",
  user: { login: "github-actions[bot]" },
  ...over,
});

const situation = (over: Partial<Situation> = {}): Situation => ({
  conclusion: "failure",
  event: "pull_request",
  headBranch: "fac-56-voice-1-4-redo-turn-an-answer",
  headRepo: REPO,
  repo: REPO,
  prNumber: 12,
  labels: [],
  rounds: 0,
  findings: ["- src/tenk/voice.py:77 [item 7 · correctness · must-fix] cut breaks 1,200"],
  fixesLast24h: 0,
  dailyLimit: 6,
  ...over,
});

describe("mustFixFindings", () => {
  it("AF1. keeps only the review bot's must-fix comments from this run, as path:line lines", () => {
    const found = mustFixFindings(
      [
        comment("[item 7 · correctness · must-fix] cut at a\n thousands   separator"),
        comment("[item 7 · correctness · nit] style"),
        comment("[item 6 · protected path · needs-human] Makefile"),
        comment("[item 7 · correctness · must-fix] from an earlier run", { created_at: "2026-12-14T00:01:00Z" }),
        comment("[item 7 · correctness · must-fix] posted by a person", { user: { login: "warehousegang" } }),
        comment("[item 2 · allowed paths · must-fix] outside paths", { path: "web/x.ts", line: null, original_line: 3 }),
      ],
      START,
    );
    expect(found).toEqual([
      "- src/tenk/voice.py:77 [item 7 · correctness · must-fix] cut at a thousands separator",
      "- web/x.ts:3 [item 2 · allowed paths · must-fix] outside paths",
    ]);
  });

  it("AF2. a body that only mentions must-fix later is not a finding", () => {
    expect(mustFixFindings([comment("Note: [item 7 · correctness · must-fix] quoted")], START)).toEqual([]);
  });
});

describe("roundsSoFar", () => {
  it("AF3. counts autofix commits only", () => {
    expect(
      roundsSoFar([
        "FAC-56: Voice 1/4: turn an answer…",
        "FAC-56: autofix round 1",
        "Merge branch 'main'",
        "FAC-56: autofix round 2\n\nbody",
        "fix: autofix round 3",
      ]),
    ).toBe(2);
  });
});

describe("decide", () => {
  it("AF4. a failed review on an agent PR with findings goes to round 1", () => {
    expect(decide(situation())).toEqual({ action: "fix", reason: "autofix round 1 of 2", round: 1 });
    expect(decide(situation({ rounds: 1 }))).toMatchObject({ action: "fix", round: 2 });
  });

  it(`AF5. after ${MAX_ROUNDS} rounds the PR goes to a human`, () => {
    expect(decide(situation({ rounds: MAX_ROUNDS }))).toEqual({
      action: "needs-human",
      reason: "still blocked after 2 autofix rounds",
    });
  });

  it("AF6. a failed review with no must-fix finding (a crash or turn limit) goes to a human, not an agent", () => {
    expect(decide(situation({ findings: [] }))).toEqual({
      action: "needs-human",
      reason: "review failed without must-fix findings",
    });
  });

  it("AF7. skips passing reviews, other events, non-agent branches, forks, closed PRs and needs-human PRs", () => {
    const cases: [Partial<Situation>, string][] = [
      [{ conclusion: "success" }, "review success"],
      [{ conclusion: "cancelled" }, "review cancelled"],
      [{ event: "push" }, "event push"],
      [{ headBranch: "factory/autofix" }, "not an agent branch"],
      [{ headBranch: "fac-x" }, "not an agent branch"],
      [{ headRepo: "someone/sec-10k-rag" }, "head repo is a fork"],
      [{ prNumber: null }, "no open PR for the branch"],
      [{ labels: ["needs-human"] }, "already needs-human"],
    ];
    for (const [over, reason] of cases) expect(decide(situation(over)), reason).toEqual({ action: "skip", reason });
  });

  it("AF8. needs-human beats the round limit: a labelled PR is never touched again", () => {
    expect(decide(situation({ labels: ["needs-human"], rounds: 5 })).action).toBe("skip");
  });
});

describe("daily limit", () => {
  it("AF14. at the 24-hour limit a blocked PR goes to a human instead of starting an agent", () => {
    expect(decide(situation({ fixesLast24h: 5 })).action).toBe("fix");
    expect(decide(situation({ fixesLast24h: 6 }))).toEqual({
      action: "needs-human",
      reason: "autofix limit reached: 6 fixes in the last 24 hours (limit 6)",
    });
    expect(decide(situation({ dailyLimit: 0 })).action).toBe("needs-human");
  });

  it("AF15. the limit defaults to 6; a bad value is an error, never 'no limit'", () => {
    expect(DEFAULT_DAILY_LIMIT).toBe(6);
    expect(dailyLimitFrom(undefined)).toBe(6);
    expect(dailyLimitFrom("")).toBe(6);
    expect(dailyLimitFrom("2")).toBe(2);
    for (const bad of ["-1", "abc", "1.5", "Infinity"]) expect(() => dailyLimitFrom(bad), bad).toThrow(/AUTOFIX_DAILY_LIMIT/);
  });

  it("AF16. counts runs whose fix job ran (finished or still running), not skipped ones", () => {
    const job = (conclusion: string | null, status = "completed") => [{ name: "decide", conclusion: "success", status }, { name: "fix", conclusion, status }];
    expect(
      countFixes([job("success"), job("failure"), job("skipped"), job(null, "in_progress"), [{ name: "decide", conclusion: "success", status: "completed" }]]),
    ).toBe(3);
  });
});

describe("findingsText", () => {
  it("AF9. caps the text the agent sees", () => {
    const long = Array.from({ length: 400 }, (_, i) => `- a.py:${i} [item 7 · correctness · must-fix] ${"x".repeat(40)}`);
    const text = findingsText(long);
    expect(text.length).toBeLessThan(8100);
    expect(text.endsWith("(truncated)")).toBe(true);
    expect(findingsText(["- a", "- b"])).toBe("- a\n- b");
  });
});

describe("main", () => {
  function setup(
    over: { conclusion?: string; commits?: string[]; comments?: ReviewComment[]; labels?: string[]; prs?: number[]; fixRuns?: number[]; limit?: string } = {},
  ) {
    const dir = mkdtempSync(join(tmpdir(), "autofix-"));
    const eventPath = join(dir, "event.json");
    writeFileSync(
      eventPath,
      JSON.stringify({
        repository: { full_name: REPO },
        workflow_run: {
          conclusion: over.conclusion ?? "failure",
          event: "pull_request",
          head_branch: "fac-56-voice-1-4-redo-turn-an-answer",
          head_sha: "abc123",
          run_started_at: START,
          head_repository: { full_name: REPO },
          pull_requests: (over.prs ?? [12]).map((number) => ({ number })),
        },
      }),
    );
    const calls: { url: string; auth: string }[] = [];
    const fetchImpl = (async (url: string, init: RequestInit = {}) => {
      const auth = String((init.headers as Record<string, string>)?.Authorization ?? "");
      calls.push({ url, auth });
      if (url.startsWith("https://api.linear.app")) {
        return Response.json({
          data: { issue: { identifier: "FAC-56", number: 56, title: "Voice 1/4 (redo)", url: "u", description: "**Allowed paths:** `src/tenk/voice.py`" } },
        });
      }
      if (url.includes("/pulls?state=open")) return Response.json([{ number: 12 }]);
      if (url.includes("/actions/workflows/autofix.yml/runs")) return Response.json({ workflow_runs: (over.fixRuns ?? []).map((id) => ({ id })).concat([{ id: 999 }]) });
      if (url.includes("/actions/runs/")) return Response.json({ jobs: [{ name: "fix", conclusion: "success", status: "completed" }] });
      if (url.includes("/pulls/12/commits")) return Response.json((over.commits ?? []).map((message) => ({ commit: { message } })));
      if (url.includes("/pulls/12/comments")) return Response.json(over.comments ?? [comment("[item 7 · correctness · must-fix] cut breaks 1,200")]);
      if (url.endsWith("/pulls/12")) return Response.json({ state: "open", labels: (over.labels ?? []).map((name) => ({ name })) });
      return new Response("not found", { status: 404 });
    }) as typeof fetch;
    const env = {
      GITHUB_EVENT_PATH: eventPath,
      GH_TOKEN,
      LINEAR_API_KEY: LINEAR_KEY,
      OUT_DIR: join(dir, "out"),
      GITHUB_OUTPUT: join(dir, "github-output"),
      GITHUB_RUN_ID: "999",
      AUTOFIX_DAILY_LIMIT: over.limit ?? "",
    };
    writeFileSync(env.GITHUB_OUTPUT, "");
    return { dir, env, calls, fetchImpl };
  }

  it("AF10. writes the fix input (ticket, branch, findings, round) and action=fix", async () => {
    const { env, calls, fetchImpl } = setup();
    expect(await main(env, fetchImpl)).toMatchObject({ action: "fix", round: 1 });
    const input = JSON.parse(readFileSync(join(env.OUT_DIR, "fix-input.json"), "utf8"));
    expect(input).toMatchObject({
      identifier: "FAC-56",
      number: 56,
      branch: "fac-56-voice-1-4-redo-turn-an-answer",
      headSha: "abc123",
      pr: 12,
      round: 1,
      findings: "- src/tenk/voice.py:77 [item 7 · correctness · must-fix] cut breaks 1,200",
    });
    expect(readFileSync(env.GITHUB_OUTPUT, "utf8")).toBe("action=fix\npr=12\n");
    expect(calls.find((c) => c.url.includes("linear"))?.auth).toBe(LINEAR_KEY);
    expect(calls.filter((c) => c.url.includes("github")).every((c) => c.auth === `Bearer ${GH_TOKEN}`)).toBe(true);
  });

  it("AF11. two autofix commits already: action=needs-human, still writes the ticket for the label step", async () => {
    const { env, fetchImpl } = setup({ commits: ["FAC-56: x", "FAC-56: autofix round 1", "FAC-56: autofix round 2"] });
    expect((await main(env, fetchImpl)).action).toBe("needs-human");
    expect(JSON.parse(readFileSync(join(env.OUT_DIR, "fix-input.json"), "utf8")).identifier).toBe("FAC-56");
  });

  it("AF12. finds the PR by branch when the event lists none", async () => {
    const { env, calls, fetchImpl } = setup({ prs: [] });
    expect((await main(env, fetchImpl)).action).toBe("fix");
    expect(calls.some((c) => c.url.includes("/pulls?state=open&head=warehousegang:fac-56-"))).toBe(true);
  });

  it("AF17. counts other autofix runs of the last 24 hours (not this one) against the limit", async () => {
    const a = setup({ fixRuns: [1, 2], limit: "3" });
    expect((await main(a.env, a.fetchImpl)).action).toBe("fix");
    expect(a.calls.some((c) => c.url.includes("/actions/runs/999/"))).toBe(false);
    const b = setup({ fixRuns: [1, 2, 3], limit: "3" });
    expect(await main(b.env, b.fetchImpl)).toMatchObject({ action: "needs-human", reason: expect.stringContaining("limit reached") });
  });

  it("AF13. a passing review is skipped without calling Linear or writing input", async () => {
    const { env, calls, fetchImpl } = setup({ conclusion: "success" });
    expect((await main(env, fetchImpl)).action).toBe("skip");
    expect(calls.some((c) => c.url.includes("linear"))).toBe(false);
    expect(readFileSync(env.GITHUB_OUTPUT, "utf8")).toBe("action=skip\npr=12\n");
  });
});
