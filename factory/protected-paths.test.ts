import { spawnSync } from "node:child_process";
import { join } from "node:path";
import fc from "fast-check";
import { describe, expect, it } from "vitest";
import {
  HOME_REPO,
  type ChangedFile,
  type GithubPr,
  type PrInfo,
  decide,
  fromGithub,
  isProtected,
  isProtectedChange,
} from "./protected-paths";

const file = (path: string, over: Partial<ChangedFile> = {}): ChangedFile => ({
  path,
  status: "modified",
  additions: 1,
  deletions: 0,
  ...over,
});

const pr = (over: Partial<PrInfo> = {}): PrInfo => ({
  headRef: "fac-12-add-runs-filter",
  headRepo: HOME_REPO,
  isDraft: false,
  labels: [],
  review: "pending",
  files: [file("src/app/page.tsx", { additions: 10 })],
  ...over,
});

describe("isProtected", () => {
  it("1. anything under .github/ is protected", () => {
    expect(isProtected(".github/workflows/ci.yml")).toBe(true);
    expect(isProtected(".github/pull_request_template.md")).toBe(true);
  });

  it("2. CLAUDE.md and AGENTS.md are protected anywhere, in any case", () => {
    for (const p of ["CLAUDE.md", "AGENTS.md", "docs/claude.md", "src/Agents.MD"]) {
      expect(isProtected(p), p).toBe(true);
    }
  });

  it("3. look-alikes are not protected", () => {
    for (const p of ["src/github/x.ts", ".githubx/a", "docs/CLAUDE.md.bak", "src/app/page.tsx", "x/.github"]) {
      expect(isProtected(p), p).toBe(false);
    }
  });
});

describe("isProtected: sec-10k-rag's machinery and quality-critical code", () => {
  it("F1. the swarm, the spend guard, answering, retrieval, ingest, evals and build files are protected", () => {
    for (const p of [
      "factory/pick-tickets.ts",
      "factory/run-agent.sh",
      "scripts/x.sh",
      "docs/review-checklist.md",
      "eval/golden.yaml",
      "eval/results/retrieval.md",
      "src/tenk/retrieval/pipeline.py",
      "src/tenk/ingest/chunk.py",
      "src/tenk/eval/metrics.py",
      "src/tenk/answer.py",
      "src/tenk/guard.py",
      "src/tenk/llm.py",
      "src/tenk/schema.sql",
      "Makefile",
      "Dockerfile",
      ".dockerignore",
      "docker-compose.yml",
      "railway.json",
      "pyproject.toml",
      "uv.lock",
      "web/package.json",
      "web/package-lock.json",
      "web/vite.config.ts",
      "web/vitest.config.ts",
      "web/tsconfig.json",
    ]) {
      expect(isProtected(p), p).toBe(true);
    }
  });

  it("F2. ordinary app code stays unprotected", () => {
    for (const p of [
      "src/tenk/voice.py",
      "src/tenk/api/main.py",
      "src/tenk/config.py",
      "tests/test_voice.py",
      "web/src/App.tsx",
      "web/src/voice/speech.ts",
      "web/src/voice/speech.test.ts",
      "src/tenk/retrievalx.py",
      "docs/blog-post.md",
      "web/src/package.json",
      "README.md",
    ]) {
      expect(isProtected(p), p).toBe(false);
    }
  });

  it("F3. a rename into or out of a protected path counts both ways", () => {
    expect(isProtectedChange(file("factory/x.ts", { status: "renamed", previousPath: "src/tenk/x.py" }))).toBe(true);
    expect(isProtectedChange(file("src/tenk/x.py", { status: "renamed", previousPath: "src/tenk/llm.py" }))).toBe(true);
    expect(isProtectedChange(file("docs/old.yaml", { status: "renamed", previousPath: "eval/golden.yaml" }))).toBe(true);
  });

  it("F4. a PR touching only factory/ needs a human and gets no auto-merge", () => {
    const d = decide(pr({ review: "success", files: [file("factory/pick-tickets.ts")] }));
    expect(d).toEqual({ action: "disable", needsHuman: true, reasons: ["protected: factory/pick-tickets.ts"] });
  });

  it("F5. removed lines in an existing Python test need a human; new tests are fine", () => {
    expect(isProtectedChange(file("tests/test_guard.py", { additions: 2, deletions: 1 }))).toBe(true);
    expect(isProtectedChange(file("tests/test_voice.py", { status: "added", additions: 80 }))).toBe(false);
    expect(isProtectedChange(file("tests/test_guard.py", { additions: 5, deletions: 0 }))).toBe(false);
  });
});

describe("isProtectedChange", () => {
  it("4. a rename into or out of a protected path counts", () => {
    expect(isProtectedChange(file("docs/ci.yml", { status: "renamed", previousPath: ".github/workflows/ci.yml" }))).toBe(true);
    expect(isProtectedChange(file(".github/x.yml", { status: "renamed", previousPath: "docs/x.yml" }))).toBe(true);
    expect(isProtectedChange(file("docs/b.md", { status: "renamed", previousPath: "docs/a.md" }))).toBe(false);
  });

  it("5. removed lines in an existing test file need a human; pure additions are fine", () => {
    expect(isProtectedChange(file("src/lib/runs.test.ts", { additions: 3, deletions: 1 }))).toBe(true);
    expect(isProtectedChange(file("e2e/smoke.spec.ts", { additions: 0, deletions: 2 }))).toBe(true);
    expect(isProtectedChange(file("e2e/helpers.ts", { deletions: 1 }))).toBe(true);
    expect(isProtectedChange(file("scripts/x.test.ts", { status: "removed", additions: 0, deletions: 0 }))).toBe(true);
    expect(isProtectedChange(file("src/lib/runs.test.ts", { additions: 20, deletions: 0 }))).toBe(false);
    expect(isProtectedChange(file("src/lib/new.test.ts", { status: "added", additions: 40 }))).toBe(false);
  });

  it("5b. renaming a test file to a non-test name needs a human", () => {
    expect(
      isProtectedChange(file("src/lib/runs.txt", { status: "renamed", previousPath: "src/lib/runs.test.ts", additions: 0 })),
    ).toBe(true);
  });

  it("5c. removed lines in non-test code are fine", () => {
    expect(isProtectedChange(file("src/lib/queries/trends.ts", { additions: 3, deletions: 9 }))).toBe(false);
  });
});

describe("decide", () => {
  it("6. clean agent PR from this repo, under the size limit: enable auto-merge", () => {
    expect(decide(pr({ review: "success" }))).toEqual({ action: "enable", needsHuman: false, reasons: [] });
  });

  it("6b. review still running or not started yet: enable auto-merge, GitHub waits for it", () => {
    expect(decide(pr({ review: "pending" })).action).toBe("enable");
    expect(decide(pr({ review: "missing" })).action).toBe("enable");
  });

  it("7. non-agent branches are left alone: no auto-merge change, no label", () => {
    for (const headRef of ["admin/fac-5-automerge", "main", "xfac-1", "feature/fac-1", "FAC-1-x"]) {
      expect(decide(pr({ headRef })), headRef).toEqual({ action: "skip", needsHuman: false, reasons: ["not an agent branch"] });
    }
  });

  it("8. a fork never gets auto-merge, even on a fac-* branch", () => {
    for (const headRepo of ["warehousegang/factory-dashboard", "someone/sec-10k-rag", "warehousegang/factory-dashboard-fork", ""]) {
      const d = decide(pr({ headRepo }));
      expect(d.action, headRepo).toBe("skip");
      expect(d.reasons).toContain("head repo is not " + HOME_REPO);
    }
  });

  it("9. review that did not pass (skipped, neutral, cancelled, failure): no auto-merge", () => {
    for (const review of ["skipped", "neutral", "cancelled", "failure"] as const) {
      const d = decide(pr({ review }));
      expect(d.action, review).toBe("disable");
      expect(d.needsHuman).toBe(false);
    }
  });

  it("10. size: 400 code lines merges, 401 needs a human, tests do not count", () => {
    expect(decide(pr({ files: [file("src/a.ts", { additions: 300, deletions: 100 })] })).action).toBe("enable");
    const big = decide(pr({ files: [file("src/a.ts", { additions: 301, deletions: 100 })] }));
    expect(big).toEqual({ action: "disable", needsHuman: true, reasons: ["401 code lines (limit 400)"] });
    expect(decide(pr({ files: [file("src/a.test.ts", { status: "added", additions: 2000 })] })).action).toBe("enable");
  });

  it("11. a protected change needs a human and gets no auto-merge", () => {
    const d = decide(pr({ files: [file("src/a.ts"), file(".github/workflows/ci.yml")] }));
    expect(d).toEqual({ action: "disable", needsHuman: true, reasons: ["protected: .github/workflows/ci.yml"] });
  });

  it("12. a PR already labelled needs-human gets auto-merge turned off", () => {
    const d = decide(pr({ labels: ["bug", "needs-human"] }));
    expect(d.action).toBe("disable");
    expect(d.reasons).toContain("labelled needs-human");
  });

  it("13. a draft PR gets no auto-merge", () => {
    expect(decide(pr({ isDraft: true })).action).toBe("disable");
  });

  it("14. several reasons are all reported and nothing merges", () => {
    const d = decide(
      pr({
        labels: ["needs-human"],
        files: [file("CLAUDE.md"), file("src/a.ts", { additions: 500 })],
      }),
    );
    expect(d.action).toBe("disable");
    expect(d.needsHuman).toBe(true);
    expect(d.reasons).toEqual(["protected: CLAUDE.md", "501 code lines (limit 400)", "labelled needs-human"]);
  });

  it("property: any PR with a protected path is never auto-merged", () => {
    const seg = fc.stringMatching(/^[A-Za-z0-9._-]{1,8}$/);
    const anyPath = fc.array(seg, { minLength: 1, maxLength: 4 }).map((s) => s.join("/"));
    const protectedPath = fc.oneof(
      anyPath.map((p) => `.github/${p}`),
      fc.tuple(fc.array(seg, { maxLength: 3 }), fc.constantFrom("CLAUDE.md", "AGENTS.md", "claude.md", "Agents.Md")).map(
        ([dirs, name]) => [...dirs, name].join("/"),
      ),
    );
    const anyFile = fc.record({
      path: anyPath,
      status: fc.constantFrom("added", "modified", "removed", "renamed"),
      additions: fc.nat(300),
      deletions: fc.nat(300),
    });
    const prArb = fc.record({
      headRef: fc.oneof(fc.constant("fac-1-x"), fc.string()),
      headRepo: fc.oneof(fc.constant(HOME_REPO), fc.string()),
      isDraft: fc.boolean(),
      labels: fc.array(fc.constantFrom("needs-human", "bug", "scenario-4")),
      review: fc.constantFrom("success", "pending", "missing", "skipped", "failure", "neutral", "cancelled"),
      others: fc.array(anyFile, { maxLength: 5 }),
      bad: fc.record({ path: protectedPath, renamedFrom: fc.boolean() }),
      at: fc.nat(),
    });
    fc.assert(
      fc.property(prArb, ({ others, bad, at, ...rest }) => {
        const badFile: ChangedFile = bad.renamedFrom
          ? { path: "docs/moved.txt", previousPath: bad.path, status: "renamed", additions: 0, deletions: 0 }
          : { path: bad.path, status: "modified", additions: 1, deletions: 0 };
        const files: ChangedFile[] = [...others];
        files.splice(at % (files.length + 1), 0, badFile);
        expect(decide({ ...rest, files }).action).not.toBe("enable");
      }),
      { numRuns: 500 },
    );
  });
});

describe("fromGithub", () => {
  it("maps the pulls/files API shape and the check-run state", () => {
    const info = fromGithub({
      headRef: "fac-1-x",
      headRepo: HOME_REPO,
      isDraft: false,
      labels: ["needs-human"],
      review: { status: "completed", conclusion: "skipped" },
      files: [{ filename: "b.ts", previous_filename: "a.ts", status: "renamed", additions: 2, deletions: 1 }],
    });
    expect(info).toEqual({
      headRef: "fac-1-x",
      headRepo: HOME_REPO,
      isDraft: false,
      labels: ["needs-human"],
      review: "skipped",
      files: [{ path: "b.ts", previousPath: "a.ts", status: "renamed", additions: 2, deletions: 1 }],
    });
  });

  it("maps review states: none is missing, queued or in progress is pending", () => {
    const review = (r: GithubPr["review"]) => fromGithub({ headRef: "", headRepo: "", isDraft: false, labels: [], review: r, files: [] }).review;
    expect(review(null)).toBe("missing");
    expect(review({ status: "queued", conclusion: null })).toBe("pending");
    expect(review({ status: "in_progress", conclusion: null })).toBe("pending");
    expect(review({ status: "completed", conclusion: "success" })).toBe("success");
    expect(review({ status: "completed", conclusion: "timed_out" })).toBe("failure");
  });
});

describe("CLI", () => {
  it("reads the GitHub JSON on stdin and prints the decision", () => {
    const input = JSON.stringify({
      headRef: "fac-1-x",
      headRepo: HOME_REPO,
      isDraft: false,
      labels: [],
      review: null,
      files: [{ filename: ".github/workflows/ci.yml", status: "modified", additions: 1, deletions: 1 }],
    });
    const out = spawnSync("npx", ["tsx", join(__dirname, "protected-paths.ts")], { input, encoding: "utf8" });
    expect(out.status).toBe(0);
    expect(JSON.parse(out.stdout)).toEqual({
      action: "disable",
      needsHuman: true,
      reasons: ["protected: .github/workflows/ci.yml"],
    });
  });
});
