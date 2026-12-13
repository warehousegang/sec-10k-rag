import { spawnSync } from "node:child_process";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { LIMIT, codeLines, isOverLimit, parseNumstat } from "./pr-size";

const f = (path: string, additions: number, deletions = 0) => ({ path, additions, deletions });

describe("codeLines", () => {
  it("1. counts additions plus deletions of a code file", () => {
    expect(codeLines([f("src/lib/runs.ts", 10, 5)])).toBe(15);
  });

  it("2. leaves out *.test.* anywhere", () => {
    expect(codeLines([f("src/lib/a.test.ts", 50), f("scripts/x.test.ts", 20, 3)])).toBe(0);
  });

  it("3. leaves out *.spec.* anywhere", () => {
    expect(codeLines([f("e2e/smoke.spec.ts", 30), f("src/x.spec.tsx", 12)])).toBe(0);
  });

  it("4. leaves out everything under e2e/", () => {
    expect(codeLines([f("e2e/global-setup.ts", 40)])).toBe(0);
  });

  it("5. leaves out package-lock.json", () => {
    expect(codeLines([f("package-lock.json", 3000, 2000)])).toBe(0);
  });

  it("6. leaves out tests/**, uv.lock and eval/results/** but counts eval sets and code", () => {
    expect(
      codeLines([
        f("tests/test_voice.py", 300),
        f("uv.lock", 900),
        f("eval/results/run.questions.jsonl", 500),
        f("eval/golden.yaml", 4),
        f("src/tenk/voice.py", 7),
      ]),
    ).toBe(11);
  });

  it("7. 300 code lines + 300 test lines counts as 300, not flagged", () => {
    const n = codeLines([f("src/lib/feature.ts", 300), f("src/lib/feature.test.ts", 300)]);
    expect(n).toBe(300);
    expect(isOverLimit(n)).toBe(false);
  });

  it("8. 450 code lines counts as 450 and is flagged", () => {
    const n = codeLines([f("src/lib/a.ts", 250), f("scripts/b.ts", 150, 50)]);
    expect(n).toBe(450);
    expect(isOverLimit(n)).toBe(true);
  });

  it("9. 400 is not flagged, 401 is", () => {
    expect(LIMIT).toBe(400);
    expect(isOverLimit(400)).toBe(false);
    expect(isOverLimit(401)).toBe(true);
  });
});

describe("parseNumstat", () => {
  it("10. parses git diff --numstat, binary as 0, renames by new path", () => {
    const text = [
      "10\t2\tsrc/lib/runs.ts",
      "-\t-\tpublic/logo.png",
      "4\t1\tsrc/{old => new}/thing.ts",
      "3\t0\told-name.ts => src/new-name.test.ts",
      "",
    ].join("\n");
    expect(parseNumstat(text)).toEqual([
      f("src/lib/runs.ts", 10, 2),
      f("public/logo.png", 0, 0),
      f("src/new/thing.ts", 4, 1),
      f("src/new-name.test.ts", 3, 0),
    ]);
  });
});

describe("CLI", () => {
  const run = (stdin: string) =>
    spawnSync("npx", ["tsx", join(__dirname, "pr-size.ts")], { input: stdin, encoding: "utf8" });

  it("11. prints the count and exits 0 at or under the limit", () => {
    const r = run("300\t0\tsrc/a.ts\n300\t0\tsrc/a.test.ts\n");
    expect(r.stdout.trim()).toBe("code lines changed: 300 (limit 400)");
    expect(r.status).toBe(0);
  });

  it("11. exits non-zero over the limit", () => {
    const r = run("450\t0\tsrc/a.ts\n");
    expect(r.stdout.trim()).toBe("code lines changed: 450 (limit 400)");
    expect(r.status).not.toBe(0);
  });
});
