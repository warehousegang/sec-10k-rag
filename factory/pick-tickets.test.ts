import { describe, expect, it, vi } from "vitest";
import { type Issue, allowedPaths, fetchIssues, pickTickets, run, slim } from "./pick-tickets";

let seq = 0;
function issue(over: Partial<Issue> = {}): Issue {
  seq += 1;
  return {
    identifier: `FAC-${100 + seq}`,
    number: 100 + seq,
    title: `Ticket ${seq}`,
    url: `https://linear.app/x/issue/FAC-${100 + seq}`,
    description: `**Allowed paths:** \`src/feature-${seq}.ts\`\n\n**Acceptance**\n\n1. Works.\n\n**Test command:** \`npm test\``,
    createdAt: new Date(Date.UTC(2026, 0, 1, 0, seq)).toISOString(),
    state: "Todo",
    labels: ["agent-ready-10k"],
    blockerStates: [],
    ...over,
  };
}

const ids = (xs: { identifier: string }[]) => xs.map((x) => x.identifier);

describe("pickTickets", () => {
  it("1. picks agent-ready issues in Todo or Backlog", () => {
    const a = issue({ state: "Todo" });
    const b = issue({ state: "Backlog" });
    expect(ids(pickTickets([a, b], 3))).toEqual([a.identifier, b.identifier]);
  });

  it("2. leaves out issues without agent-ready", () => {
    expect(pickTickets([issue({ labels: ["scenario-1"] })], 3)).toEqual([]);
  });

  it("10K-1. never picks a dashboard ticket: plain agent-ready is not agent-ready-10k", () => {
    expect(pickTickets([issue({ labels: ["agent-ready"] })], 3)).toEqual([]);
  });

  it("3. leaves out issues in any other state", () => {
    const states = ["In Progress", "In Review", "Done", "Canceled", "Duplicate"];
    expect(pickTickets(states.map((state) => issue({ state })), 3)).toEqual([]);
  });

  it("4. leaves out an issue with an open blocker, picks it when blockers are closed", () => {
    const blocked = issue({ blockerStates: ["completed", "started"] });
    const unblocked = issue({ blockerStates: ["completed", "canceled"] });
    expect(ids(pickTickets([blocked, unblocked], 3))).toEqual([unblocked.identifier]);
  });

  it("5. skips an issue whose allowed paths overlap one already picked", () => {
    const a = issue({ description: "**Allowed paths:** `src/lib/`, `README.md`" });
    const sameFile = issue({ description: "**Allowed paths:** `README.md`" });
    const insideDir = issue({ description: "**Allowed paths:** `src/lib/runs.ts`" });
    const separate = issue({ description: "**Allowed paths:** `src/app/page.tsx`" });
    expect(ids(pickTickets([a, sameFile, insideDir, separate], 3))).toEqual([
      a.identifier,
      separate.identifier,
    ]);
  });

  it("6. skips an issue with no allowed paths line", () => {
    expect(pickTickets([issue({ description: "Do the thing." })], 3)).toEqual([]);
  });

  it("7. returns at most N issues, oldest first", () => {
    const xs = [issue(), issue(), issue(), issue()];
    const picked = pickTickets([...xs].reverse(), 3);
    expect(ids(picked)).toEqual(ids(xs.slice(0, 3)));
  });

  it("8. returns an empty list when nothing is eligible", () => {
    expect(pickTickets([], 3)).toEqual([]);
  });

  it("17. never picks scenario-4 or needs-human, even with agent-ready", () => {
    const s4 = issue({ labels: ["agent-ready-10k", "scenario-4"] });
    const nh = issue({ labels: ["agent-ready-10k", "needs-human"] });
    expect(pickTickets([s4, nh], 3)).toEqual([]);
  });

  it("FAC-25. never re-picks a ticket in In Review, even with agent-ready", () => {
    expect(pickTickets([issue({ state: "In Review", labels: ["agent-ready-10k"] })], 3)).toEqual([]);
  });

  it("FAC-25. parses an **Acceptance:** heading (with colon) into a non-empty section", () => {
    const d = "**Allowed paths:** `src/a.ts`\n\n**Acceptance:**\n\n1. Colon works.\n\n**Test command:** `npm test`";
    const [p] = pickTickets([issue({ description: d })], 3);
    expect(p.prBody).toMatch(/- \*\*Acceptance:\*\*\n\n1\. Colon works\.\n/);
  });

  it("FAC-25. parses a ## Acceptance heading, ending at the next ## or **Test command**", () => {
    const d1 = "**Allowed paths:** `src/b.ts`\n\n## Acceptance\n\n1. Hash works.\n\n## Notes\n\nNOT-ACCEPTANCE";
    const d2 = "**Allowed paths:** `src/c.ts`\n\n## Acceptance\n\n1. Also works.\n\n**Test command:** `npm run x`";
    const [p1, p2] = pickTickets([issue({ description: d1 }), issue({ description: d2 })], 3);
    expect(p1.prBody).toContain("1. Hash works.");
    expect(p1.prBody).not.toContain("NOT-ACCEPTANCE");
    expect(p2.prBody).toContain("1. Also works.");
    expect(p2.prBody.split("- **Test command:**")[0]).not.toContain("npm run x");
  });

  it("FAC-25. a backticked **Acceptance** in prose doesn't start the section early", () => {
    const d =
      "**Why:** the parser only knows `**Acceptance**`, so PROSE-AFTER-MENTION leaks.\n\n" +
      "**Allowed paths:** `src/d.ts`\n\n**Acceptance**\n\n1. Real item.\n\n**Test command:** `npm test`";
    const [p] = pickTickets([issue({ description: d })], 3);
    expect(p.prBody).toMatch(/- \*\*Acceptance:\*\*\n\n1\. Real item\.\n/);
    expect(p.prBody).not.toContain("PROSE-AFTER-MENTION");
  });

  it("FAC-25. still parses a plain **Acceptance** heading", () => {
    const [p] = pickTickets([issue()], 3);
    expect(p.prBody).toMatch(/- \*\*Acceptance:\*\*\n\n1\. Works\.\n/);
  });

  it("builds branch fac-<n>-<slug> and a PR body with the contract block", () => {
    const [p] = pickTickets([issue({ number: 42, title: "Add a README line!" })], 3);
    expect(p.branch).toBe("fac-42-add-a-readme-line");
    expect(p.prBody).toContain("## Task contract");
    expect(p.prBody).toContain("`src/feature-");
    expect(p.prBody).toContain("1. Works.");
  });
});

describe("FAC-34. allowedPaths adds co-located unit tests", () => {
  const paths = (line: string) => allowedPaths(`**Allowed paths:** ${line}\n\n**Acceptance**\n\n1. x.`);

  it("A1. a .ts file under src/ also allows its .test.ts; the word 'tests' and e2e paths are kept as they are", () => {
    expect(paths("`src/lib/queries/runs.ts`, tests and `e2e/runs.spec.ts`")).toEqual([
      "src/lib/queries/runs.ts",
      "e2e/runs.spec.ts",
      "src/lib/queries/runs.test.ts",
    ]);
  });

  it("A2. a folder (with or without /**) also allows every .test.ts inside it", () => {
    expect(paths("`src/components/x/**`, `scripts/tools/`")).toEqual([
      "src/components/x",
      "scripts/tools",
      "src/components/x/**/*.test.ts",
      "scripts/tools/**/*.test.ts",
    ]);
  });

  it("A3. 'tests and `e2e/a.spec.ts`' yields the e2e path plus the co-located patterns; 'tests' alone yields nothing", () => {
    expect(paths("tests and `e2e/a.spec.ts`")).toEqual(["e2e/a.spec.ts"]);
    expect(paths("`src/lib/a.ts`, tests and `e2e/a.spec.ts`")).toEqual([
      "src/lib/a.ts",
      "e2e/a.spec.ts",
      "src/lib/a.test.ts",
    ]);
    expect(paths("tests")).toEqual([]);
  });

  it("A4. adds nothing for .tsx files, non-code files, folders outside src/ and scripts/, or test files", () => {
    expect(
      paths("`src/app/page.tsx`, `public/diagrams`, `README.md`, `e2e/x.spec.ts`, `src/lib/a.test.ts`, `src/app/styles.css`"),
    ).toEqual(["src/app/page.tsx", "public/diagrams", "README.md", "e2e/x.spec.ts", "src/lib/a.test.ts", "src/app/styles.css"]);
  });

  it("10K-2. a Python module under src/tenk/ also allows tests/test_<module>.py; __init__.py adds nothing", () => {
    expect(paths("`src/tenk/voice.py`, `src/tenk/api/main.py`, `src/tenk/api/__init__.py`")).toEqual([
      "src/tenk/voice.py",
      "src/tenk/api/main.py",
      "src/tenk/api/__init__.py",
      "tests/test_voice.py",
      "tests/test_main.py",
    ]);
  });

  it("10K-3. a .ts file or folder under web/src/ allows its Vitest tests", () => {
    expect(paths("`web/src/voice/speech.ts`, `web/src/voice/`, `web/src/voice/VoiceMode.tsx`")).toEqual([
      "web/src/voice/speech.ts",
      "web/src/voice",
      "web/src/voice/VoiceMode.tsx",
      "web/src/voice/speech.test.ts",
      "web/src/voice/**/*.test.ts",
    ]);
  });

  it("A5. the PR body's Allowed paths line lists the added test patterns", () => {
    const d = "**Allowed paths:** `src/lib/queries/runs.ts`, tests and `e2e/runs.spec.ts`\n\n**Acceptance**\n\n1. x.";
    const [p] = pickTickets([issue({ description: d })], 3);
    expect(p.prBody).toContain(
      "- **Allowed paths:** `src/lib/queries/runs.ts`, `e2e/runs.spec.ts`, `src/lib/queries/runs.test.ts`",
    );
  });
});

describe("FAC-36. allowedPaths keeps only backticked text that looks like a path", () => {
  const paths = (line: string) => allowedPaths(`**Allowed paths:** ${line}\n\n**Acceptance**\n\n1. x.`);

  it("A8. `latest-run-ticket` (a test ID) is dropped; `src/app/page.tsx` is kept", () => {
    expect(paths("`src/app/page.tsx` (the `latest-run-ticket` test ID stays)")).toEqual(["src/app/page.tsx"]);
  });

  it("A9. text with a / or a file extension counts; bare words, flags and commands do not", () => {
    expect(paths("`README.md`, `drizzle/`, `src/lib/a.ts`, `agent-ready`, `--coverage`, `npm test`, `scenario-4`")).toEqual([
      "README.md",
      "drizzle",
      "src/lib/a.ts",
      "src/lib/a.test.ts",
    ]);
  });

  it("A10. a ticket whose only backticked words are not paths has no allowed paths, so it is never picked", () => {
    expect(paths("`agent-ready` only")).toEqual([]);
    expect(pickTickets([issue({ description: "**Allowed paths:** `latest-run-ticket`\n\n**Acceptance**\n\n1. x." })], 3)).toEqual([]);
  });
});

describe("FAC-34. contract", () => {
  it("A6. copies the ticket's Test command unchanged", () => {
    const cmd = "`npm test -- scripts --coverage.enabled=false`";
    const d = `**Allowed paths:** \`src/z.ts\`\n\n**Acceptance**\n\n1. x.\n\n**Test command:** ${cmd}`;
    const [p] = pickTickets([issue({ description: d })], 3);
    expect(p.prBody).toContain(`- **Test command:** ${cmd}\n`);
  });

  it("A7. the Evidence section is a marker the publish step fills from the agent's EVIDENCE.md, not a fixed line", () => {
    const [p] = pickTickets([issue()], 3);
    expect(p.prBody).toContain("- **Evidence:**");
    expect(p.prBody).toContain("<!-- agent-evidence -->");
    expect(p.prBody).not.toContain("CI on this PR and the run-log artifact of the nightly run.");
  });
});

function linearResponse(nodes: unknown[]) {
  return new Response(JSON.stringify({ data: { issues: { nodes } } }), { status: 200 });
}

describe("fetchIssues", () => {
  it("9. sends the key only in the Authorization header and maps the response", async () => {
    const fetchImpl = vi.fn(async () =>
      linearResponse([
        {
          identifier: "FAC-7",
          number: 7,
          title: "T",
          url: "u",
          description: "d",
          createdAt: "2026-01-01T00:00:00Z",
          state: { name: "Todo" },
          labels: { nodes: [{ name: "agent-ready-10k" }] },
          inverseRelations: {
            nodes: [
              { type: "blocks", issue: { state: { type: "started" } } },
              { type: "related", issue: { state: { type: "started" } } },
            ],
          },
        },
      ]),
    );
    const issues = await fetchIssues("lin_secret", fetchImpl);
    const [url, init] = fetchImpl.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe("https://api.linear.app/graphql");
    expect((init.headers as Record<string, string>).Authorization).toBe("lin_secret");
    expect(String(init.body)).not.toContain("lin_secret");
    expect(issues).toEqual([
      {
        identifier: "FAC-7",
        number: 7,
        title: "T",
        url: "u",
        description: "d",
        createdAt: "2026-01-01T00:00:00Z",
        state: "Todo",
        labels: ["agent-ready-10k"],
        blockerStates: ["started"],
      },
    ]);
  });

  it("10K-4. the Linear query asks only for agent-ready-10k tickets in the FAC team", async () => {
    const fetchImpl = vi.fn(async () => linearResponse([]));
    await fetchIssues("k", fetchImpl);
    const [, init] = fetchImpl.mock.calls[0] as unknown as [string, RequestInit];
    const query = JSON.parse(String(init.body)).query as string;
    expect(query).toContain('labels: { name: { eq: "agent-ready-10k" } }');
    expect(query).toContain('team: { key: { eq: "FAC" } }');
  });

  it("9. fails on a Linear API error", async () => {
    const fetchImpl = vi.fn(async () => new Response("nope", { status: 401 }));
    await expect(fetchIssues("lin_secret", fetchImpl)).rejects.toThrow(/Linear API error/);
    const gqlError = vi.fn(async () => new Response(JSON.stringify({ errors: [{}] }), { status: 200 }));
    await expect(fetchIssues("lin_secret", gqlError)).rejects.toThrow(/Linear API error/);
  });
});

describe("run", () => {
  it("8 + 10. prints nothing to do, outputs count 0, never prints the key", async () => {
    const lines: string[] = [];
    const out = await run({
      apiKey: "lin_secret",
      n: 3,
      fetchImpl: async () => linearResponse([]),
      log: (s) => lines.push(s),
    });
    expect(out).toEqual({ count: 0, matrix: [] });
    expect(lines.join("\n")).toContain("nothing to do");
    expect(lines.join("\n")).not.toContain("lin_secret");
  });

  it("10. error messages never contain the key", async () => {
    const lines: string[] = [];
    const err = await run({
      apiKey: "lin_secret",
      n: 3,
      fetchImpl: async () => new Response("bad key lin_secret", { status: 401 }),
      log: (s) => lines.push(s),
    }).catch((e: Error) => e);
    expect(String(err)).not.toContain("lin_secret");
    expect(lines.join("\n")).not.toContain("lin_secret");
  });
});

describe("10K-5. job output", () => {
  it("the matrix output carries only identifiers and numbers, never ticket text", () => {
    const picked = pickTickets([issue({ description: "**Allowed paths:** `src/x.ts`\n\nsecret-looking text" })], 3);
    expect(slim(picked)).toEqual([{ identifier: picked[0].identifier, number: picked[0].number }]);
    expect(JSON.stringify(slim(picked))).not.toContain("secret-looking");
  });
});
