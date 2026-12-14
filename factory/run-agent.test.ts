import { spawnSync } from "node:child_process";
import { chmodSync, existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { beforeEach, describe, expect, it } from "vitest";

const SCRIPT = join(__dirname, "run-agent.sh");
// Next's types make NODE_ENV required on ProcessEnv; these child envs don't need it.
const envOf = (e: Record<string, string>) => e as unknown as NodeJS.ProcessEnv;
const sh = (cmd: string, cwd?: string) => spawnSync("bash", ["-c", cmd], { cwd, encoding: "utf8" });

// The agent's env is scrubbed, so the fake claude reads its mode from a file next to itself.
const FAKE_CLAUDE = `#!/usr/bin/env bash
FAKE_DIR=$(dirname "$0")
printf '%s\\n' "$@" > "$FAKE_DIR/claude.args"; env > "$FAKE_DIR/claude.env"
case "$(cat "$FAKE_DIR/mode")" in
  sleep) sleep 30 ;;
  error) echo '{"is_error":true,"num_turns":1,"total_cost_usd":0.01}'; exit 1 ;;
  nochange) echo '{"is_error":false,"num_turns":2,"total_cost_usd":0.02,"modelUsage":{"claude-sonnet-5-5":{}}}' ;;
  evidence) echo "agent line" >> README.md; cp "$FAKE_DIR/evidence.md" EVIDENCE.md
     echo '{"is_error":false,"num_turns":7,"total_cost_usd":0.42,"modelUsage":{"claude-sonnet-5-5":{}}}' ;;
  twomodels) echo '{"is_error":false,"num_turns":3,"total_cost_usd":0.31,"modelUsage":{"claude-haiku-5-5":{"costUSD":0.01},"claude-sonnet-5-5":{"costUSD":0.30}}}' ;;
  *) echo "agent line" >> README.md
     echo '{"is_error":false,"num_turns":7,"total_cost_usd":0.42,"modelUsage":{"claude-sonnet-5-5":{}}}' ;;
esac`;
const FAKE_GH = `#!/usr/bin/env bash
printf '%s\\n' "$@" > "$FAKE_DIR/gh.args"
while [ $# -gt 0 ]; do [ "$1" = --body-file ] && cp "$2" "$FAKE_DIR/pr-body.md"; shift; done
echo https://github.com/o/r/pull/99`;
// Appends every call, so a test can see all Linear requests of one run. One reply serves every query.
const FAKE_CURL = `#!/usr/bin/env bash
printf '%s\\n' "$@" >> "$FAKE_DIR/curl.args"
[ -e "$FAKE_DIR/reply.json" ] && { cat "$FAKE_DIR/reply.json"; exit 0; }
STATES='[{"id":"state-in-review"}]'; [ -e "$FAKE_DIR/no-review-state" ] && STATES='[]'
echo '{"data":{"commentCreate":{"success":true},"issueUpdate":{"success":true},"issueAddLabel":{"success":true},
"issue":{"team":{"states":{"nodes":'"$STATES"'}}},"issueLabels":{"nodes":[{"id":"label-needs-human"}]}}}'`;
const curlCalls = () => (existsSync(join(fake, "curl.args")) ? readFileSync(join(fake, "curl.args"), "utf8") : "");

const TICKET = {
  identifier: "FAC-42",
  number: 42,
  title: "Add a README line",
  url: "https://linear.app/x/issue/FAC-42",
  description: "**Allowed paths:** `README.md`\n\nAdd one line.",
  branch: "fac-42-add-a-readme-line",
  prBody: "## Task contract\n\n- **Task:** FAC-42",
};

let dir: string, fake: string, work: string, out: string, remote: string;

beforeEach(() => {
  dir = mkdtempSync(join(tmpdir(), "run-agent-"));
  fake = join(dir, "fake");
  out = join(dir, "out");
  remote = join(dir, "origin.git");
  work = join(dir, "work");
  mkdirSync(fake);
  mkdirSync(out);
  for (const [name, body] of [["claude", FAKE_CLAUDE], ["gh", FAKE_GH], ["curl", FAKE_CURL]]) {
    writeFileSync(join(fake, name), body);
    chmodSync(join(fake, name), 0o755);
  }
  sh(`git init -q --bare -b main ${remote} && git clone -q ${remote} ${work} 2>/dev/null`);
  sh(`echo hi > README.md && git add . && git -c user.name=t -c user.email=t@t commit -qm init && git push -q origin main`, work);
});

function runPhase(phase: "agent" | "publish" | "fix" | "push-fix" | "needs-human", mode = "ok", timeout = "20", ticket: object = TICKET) {
  writeFileSync(join(fake, "mode"), mode);
  return spawnSync("bash", [SCRIPT, phase], {
    cwd: work,
    encoding: "utf8",
    env: envOf({
      PATH: `${fake}:${process.env.PATH}`,
      HOME: dir,
      FAKE_DIR: fake,
      TICKET_JSON: JSON.stringify(ticket),
      OUT_DIR: out,
      WORKDIR: work,
      REPO_URL: remote,
      GITHUB_REPOSITORY: "o/r",
      AGENT_TIMEOUT_SECONDS: timeout,
      ANTHROPIC_API_KEY: "sk-ant-SECRET-A",
      LINEAR_API_KEY: "lin_SECRET_L",
      GH_TOKEN: "ghs_SECRET_G",
      GITHUB_TOKEN: "ghs_SECRET_T",
      APP_TOKEN: "ghs_SECRET_P",
    }),
  });
}

function runBoth(mode = "ok", timeout = "20") {
  const a = runPhase("agent", mode, timeout);
  const p = runPhase("publish", mode, timeout);
  return { output: [a.stdout, a.stderr, p.stdout, p.stderr].join("\n"), log: JSON.parse(readFileSync(join(out, "run-log.json"), "utf8")) };
}

const remoteHasBranch = () => sh(`git ls-remote --heads ${remote} ${TICKET.branch}`).stdout.trim() !== "";

describe("run-agent.sh", () => {
  it("11. success: pushes the branch, opens a PR with the contract, comments [agent] on Linear", () => {
    const { log } = runBoth("ok");
    expect(remoteHasBranch()).toBe(true);
    expect(sh(`git show ${TICKET.branch}:README.md`, remote).stdout).toContain("agent line");
    const gh = readFileSync(join(fake, "gh.args"), "utf8");
    expect(gh).toContain(TICKET.branch);
    expect(readFileSync(join(fake, "pr-body.md"), "utf8")).toContain("## Task contract");
    const curl = readFileSync(join(fake, "curl.args"), "utf8");
    expect(curl).toContain('"body":"[agent] PR: https://github.com/o/r/pull/99"');
    expect(log).toMatchObject({
      ticket: "FAC-42",
      pr: "https://github.com/o/r/pull/99",
      status: "pr-opened",
      turns: 7,
      total_cost_usd: 0.42,
      model: "claude-sonnet-5-5",
    });
    expect(typeof log.minutes).toBe("number");
  });

  it("12. timeout: run log says timeout, nothing pushed, no PR, no Linear comment", () => {
    const { log } = runBoth("sleep", "1");
    expect(log).toMatchObject({ ticket: "FAC-42", pr: null, status: "timeout" });
    expect(remoteHasBranch()).toBe(false);
    expect(existsSync(join(fake, "gh.args"))).toBe(false);
    expect(readFileSync(join(fake, "curl.args"), "utf8")).not.toContain("commentCreate");
  });

  it("13. agent error: status failed, no PR", () => {
    const { log } = runBoth("error");
    expect(log).toMatchObject({ status: "failed", pr: null });
    expect(remoteHasBranch()).toBe(false);
    expect(existsSync(join(fake, "gh.args"))).toBe(false);
  });

  it("14. no changes: status no-changes, no PR", () => {
    const { log } = runBoth("nochange");
    expect(log).toMatchObject({ status: "no-changes", pr: null, turns: 2 });
    expect(remoteHasBranch()).toBe(false);
    expect(existsSync(join(fake, "gh.args"))).toBe(false);
  });

  it("15. calls claude on Sonnet with a turn limit, never Opus", () => {
    runPhase("agent");
    const args = readFileSync(join(fake, "claude.args"), "utf8").split("\n");
    expect(args[args.indexOf("--model") + 1]).toMatch(/sonnet/);
    expect(args).toContain("--max-turns");
    expect(args.join(" ")).not.toMatch(/opus/i);
  });

  it("10K-5. the agent may run only the repo's make targets, never git, npm, uv or curl directly", () => {
    runPhase("agent");
    const args = readFileSync(join(fake, "claude.args"), "utf8").split("\n");
    const allowed = args[args.indexOf("--allowedTools") + 1];
    const shell = allowed.split(",").filter((t) => t.startsWith("Bash("));
    expect(shell).toEqual([
      "Bash(make fmt)",
      "Bash(make lint)",
      "Bash(make test)",
      "Bash(make web-test)",
      "Bash(make web-build)",
    ]);
    expect(args[args.indexOf("--disallowedTools") + 1]).toContain("WebFetch");
    expect(args.join("\n")).toContain("Follow AGENTS.md");
  });

  it("4. run log records the model that did the work, not a cheaper helper model", () => {
    runPhase("agent", "twomodels");
    const log = JSON.parse(readFileSync(join(out, "run-log.json"), "utf8"));
    expect(log.model).toBe("claude-sonnet-5-5");
  });

  it("15. refuses an Opus model", () => {
    const r = spawnSync("bash", [SCRIPT, "agent"], {
      encoding: "utf8",
      env: envOf({ PATH: `${fake}:${process.env.PATH}`, MODEL: "claude-opus-5-5", TICKET_JSON: "{}", OUT_DIR: out }),
    });
    expect(r.status).not.toBe(0);
    expect(existsSync(join(fake, "claude.args"))).toBe(false);
  });

  it("16. never prints a secret", () => {
    const { output } = runBoth("ok");
    for (const s of ["SECRET-A", "SECRET_L", "SECRET_G", "SECRET_T", "SECRET_P"]) expect(output).not.toContain(s);
  });

  it("FAC-25. success: moves the ticket to In Review, comments the PR, no needs-human", () => {
    const { log } = runBoth("ok");
    expect(log.status).toBe("pr-opened");
    const calls = curlCalls();
    expect(calls).toMatch(/issueUpdate[^\n]*state-in-review[^\n]*FAC-42|issueUpdate[^\n]*FAC-42[^\n]*state-in-review/);
    expect(calls).toContain('"body":"[agent] PR: https://github.com/o/r/pull/99"');
    expect(calls).not.toContain("issueAddLabel");
    expect(calls).not.toContain("needs-human");
  });

  it("FAC-25. no In Review state: still comments the PR link, then fails loudly", () => {
    writeFileSync(join(fake, "no-review-state"), "");
    runPhase("agent");
    const p = runPhase("publish");
    const calls = curlCalls();
    expect(calls).toContain('"body":"[agent] PR: https://github.com/o/r/pull/99"');
    expect(calls).not.toContain("issueUpdate");
    expect(p.status).not.toBe(0);
    expect(p.stderr).toContain("In Review state not found");
  });

  for (const [mode, timeout, status] of [
    ["sleep", "1", "timeout"],
    ["error", "20", "failed"],
    ["nochange", "20", "no-changes"],
  ]) {
    it(`FAC-25. ${status}: adds needs-human, leaves the state, no PR comment`, () => {
      const { log } = runBoth(mode, timeout);
      expect(log.status).toBe(status);
      const calls = curlCalls();
      expect(calls).toMatch(/issueAddLabel[^\n]*label-needs-human[^\n]*FAC-42|issueAddLabel[^\n]*FAC-42[^\n]*label-needs-human/);
      expect(calls).not.toContain("issueUpdate");
      expect(calls).not.toContain("commentCreate");
    });
  }

  // FAC-27: one reply serves every query, holding both the team's labels and the workspace's.
  const labelReply = (team: string[], workspace: string[]) =>
    writeFileSync(
      join(fake, "reply.json"),
      JSON.stringify({
        data: {
          issueAddLabel: { success: true },
          issue: { team: { labels: { nodes: team.map((id) => ({ id })) } } },
          issueLabels: { nodes: workspace.map((id) => ({ id })) },
        },
      }),
    );
  const addLabelCalls = () => curlCalls().split("\n").filter((l) => l.includes("issueAddLabel"));

  it("FAC-27. C1: another team's needs-human listed first: publish applies the issue's team label", () => {
    labelReply(["label-factory"], ["label-other-team", "label-factory"]);
    const { log } = runBoth("error");
    expect(log.status).toBe("failed");
    expect(addLabelCalls()).toHaveLength(1);
    expect(addLabelCalls()[0]).toContain("label-factory");
    expect(addLabelCalls()[0]).not.toContain("label-other-team");
  });

  it("FAC-27. C2: no label in the issue's team: falls back to a workspace label (one with no team)", () => {
    labelReply([], ["label-workspace"]);
    runBoth("error");
    expect(addLabelCalls()).toHaveLength(1);
    expect(addLabelCalls()[0]).toContain("label-workspace");
    const lookup = curlCalls().split("\n").find((l) => l.includes("issueLabels("));
    expect(lookup).toMatch(/team: *\{ *null: *true *\}/);
  });

  it("FAC-27. C3: neither exists: publish fails loudly and adds no label", () => {
    labelReply([], []);
    runPhase("agent", "error");
    const p = runPhase("publish", "error");
    expect(p.status).not.toBe(0);
    expect(p.stderr).toContain("needs-human label not found");
    expect(addLabelCalls()).toHaveLength(0);
  });

  it("18. the agent's environment has no GitHub or Linear token", () => {
    runPhase("agent");
    const env = readFileSync(join(fake, "claude.env"), "utf8");
    for (const v of ["LINEAR_API_KEY", "GH_TOKEN", "GITHUB_TOKEN", "APP_TOKEN"]) expect(env).not.toMatch(new RegExp(`^${v}=`, "m"));
    expect(env).toMatch(/^ANTHROPIC_API_KEY=/m);
  });
});

describe("FAC-34. run-agent.sh evidence", () => {
  const MARKED = {
    ...TICKET,
    prBody: "## Task contract\n\n- **Task:** FAC-42\n- **Allowed paths:** `README.md`\n- **Evidence:**\n\n<!-- agent-evidence -->\n\nOpened by the nightly agent.",
  };
  const withEvidence = (text: string) => {
    writeFileSync(join(fake, "evidence.md"), text);
    runPhase("agent", "evidence", "20", MARKED);
    return runPhase("publish", "evidence", "20", MARKED);
  };
  const body = () => readFileSync(join(fake, "pr-body.md"), "utf8");
  // The text between the Evidence fences.
  const fenced = () => body().split("- **Evidence:**")[1].split("```text\n")[1].split("\n```")[0];

  it("B1. the prompt asks for EVIDENCE.md, one line per acceptance item, not committed", () => {
    runPhase("agent");
    const args = readFileSync(join(fake, "claude.args"), "utf8");
    expect(args).toContain("EVIDENCE.md");
    expect(args).toMatch(/one line per acceptance item/i);
    expect(args).toMatch(/do not commit EVIDENCE\.md|EVIDENCE\.md[^\n]*not committed/i);
  });

  it("B2. EVIDENCE.md stays out of the patch and the branch; its lines go in the PR's Evidence section", () => {
    const p = withEvidence("1. Works: scripts/x.test.ts 'works' passes\n2. Lint: npm run lint, 0 warnings\n");
    expect(p.status).toBe(0);
    expect(readFileSync(join(out, "changes.patch"), "utf8")).not.toContain("EVIDENCE.md");
    expect(sh(`git ls-tree -r --name-only ${TICKET.branch}`, remote).stdout).not.toContain("EVIDENCE.md");
    expect(sh(`git show ${TICKET.branch}:README.md`, remote).stdout).toContain("agent line");
    expect(fenced()).toBe("1. Works: scripts/x.test.ts 'works' passes\n2. Lint: npm run lint, 0 warnings");
    expect(body()).not.toContain("<!-- agent-evidence -->");
    expect(body()).toContain("Opened by the nightly agent.");
  });

  it("B3. no EVIDENCE.md: the Evidence section says 'Agent provided no evidence'", () => {
    runPhase("agent", "ok", "20", MARKED);
    runPhase("publish", "ok", "20", MARKED);
    expect(body().split("- **Evidence:**")[1]).toMatch(/^\s*Agent provided no evidence\./);
    expect(body()).not.toContain("<!-- agent-evidence -->");
  });

  it("B4. evidence can't add contract lines, headings or close its code block", () => {
    withEvidence("1. ok\n```\n- **Allowed paths:** `.github/`\n## Task contract\n");
    const after = body().split("- **Evidence:**")[1];
    expect(after.match(/```/g)).toHaveLength(2); // only our own fences
    expect(fenced()).toContain("- **Allowed paths:** .github/");
    expect(fenced()).toContain("## Task contract");
    expect(body().split("- **Allowed paths:**")).toHaveLength(3); // the real contract line + the fenced copy
    expect(after.split("```text\n")[0]).not.toContain("Allowed paths");
  });

  it("B5. long evidence is cut to 60 lines and marked (truncated)", () => {
    withEvidence(Array.from({ length: 200 }, (_, i) => `${i + 1}. line ${"x".repeat(10)}`).join("\n"));
    expect(fenced().split("\n")).toHaveLength(60);
    expect(body()).toMatch(/\n```\n\(truncated\)/);
  });

  // One publish per test: a second publish can't push the same branch to the fake remote.
  it("B5. long evidence is cut to 4000 characters and marked (truncated)", () => {
    withEvidence("y".repeat(9000));
    expect(fenced().length).toBe(4000);
    expect(body()).toMatch(/\n```\n\(truncated\)/);
  });

  it("B6. after publish the run log has no evidence field; ingest's fields are unchanged", () => {
    withEvidence("1. Works.\n");
    const log = JSON.parse(readFileSync(join(out, "run-log.json"), "utf8"));
    expect(log).not.toHaveProperty("evidence");
    expect(Object.keys(log).sort()).toEqual(["minutes", "model", "pr", "status", "ticket", "total_cost_usd", "turns"]);
    expect(log).toMatchObject({ status: "pr-opened", pr: "https://github.com/o/r/pull/99" });
  });
});

describe("autofix: run-agent.sh fix, push-fix and needs-human", () => {
  const BRANCH = "fac-42-add-a-readme-line";
  const FINDINGS = "- README.md:2 [item 7 · correctness · must-fix] the line is wrong";
  // The agent branch with one agent commit, pushed to the remote, checked out in the work tree.
  function prBranch() {
    sh(`git checkout -q -b ${BRANCH} && echo first >> README.md && git -c user.name=t -c user.email=t@t commit -qam "FAC-42: x" && git push -q origin ${BRANCH}`, work);
    return sh("git rev-parse HEAD", work).stdout.trim();
  }
  const fixTicket = (headSha: string) => ({ ...TICKET, branch: BRANCH, headSha, pr: 7, round: 1, findings: FINDINGS });
  const remoteLog = () => sh(`git log --format=%s ${BRANCH}`, remote).stdout.trim().split("\n");

  it("FX1. the fix prompt carries the findings and the round, forbids editing test expectations, asks for EVIDENCE.md", () => {
    runPhase("fix", "ok", "20", fixTicket(prBranch()));
    const args = readFileSync(join(fake, "claude.args"), "utf8");
    expect(args).toContain(FINDINGS);
    expect(args).toContain("autofix round 1");
    expect(args).toMatch(/Never change or\s+delete an existing test's expected value/);
    expect(args).toContain("EVIDENCE.md");
    const list = args.split("\n");
    const shell = list[list.indexOf("--allowedTools") + 1].split(",").filter((t) => t.startsWith("Bash("));
    expect(shell).toEqual(["Bash(make fmt)", "Bash(make lint)", "Bash(make test)", "Bash(make web-test)", "Bash(make web-build)"]);
  });

  it("FX2. push-fix adds one 'autofix round 1' commit to the PR branch, comments the evidence on the PR and Linear", () => {
    const ticket = fixTicket(prBranch());
    writeFileSync(join(fake, "evidence.md"), "1. README fixed: test_readme passes\n");
    runPhase("fix", "evidence", "20", ticket);
    const p = runPhase("push-fix", "evidence", "20", ticket);
    expect(p.status).toBe(0);
    expect(remoteLog()).toEqual(["FAC-42: autofix round 1", "FAC-42: x", "init"]);
    expect(sh(`git show ${BRANCH}:README.md`, remote).stdout).toContain("agent line");
    expect(sh(`git show ${BRANCH} --name-only --format=`, remote).stdout).not.toContain("EVIDENCE.md");
    const gh = readFileSync(join(fake, "gh.args"), "utf8").split("\n");
    expect(gh.slice(0, 2)).toEqual(["pr", "comment"]);
    expect(gh).toContain("7");
    const body = readFileSync(join(fake, "pr-body.md"), "utf8");
    expect(body).toContain("**Autofix round 1**");
    expect(body).toContain("1. README fixed: test_readme passes");
    expect(curlCalls()).toContain("[agent] autofix round 1 pushed to PR #7");
    expect(JSON.parse(readFileSync(join(out, "run-log.json"), "utf8"))).toMatchObject({
      status: "fix-pushed",
      pr: "https://github.com/o/r/pull/7",
      total_cost_usd: 0.42,
    });
  });

  it("FX3. the branch moved since the review: nothing is pushed and the step fails", () => {
    const ticket = fixTicket(prBranch());
    runPhase("fix", "ok", "20", ticket);
    sh(`echo moved >> README.md && git -c user.name=t -c user.email=t@t commit -qam "human change" && git push -q origin ${BRANCH}`, work);
    const p = runPhase("push-fix", "ok", "20", ticket);
    expect(p.status).not.toBe(0);
    expect(p.stderr).toContain("moved since the review");
    expect(remoteLog()[0]).toBe("human change");
    expect(curlCalls()).not.toContain("commentCreate");
  });

  it("FX4. the fixing agent made no changes or failed: no push, ticket gets needs-human", () => {
    for (const mode of ["nochange", "error"]) {
      const ticket = fixTicket(prBranch());
      runPhase("fix", mode, "20", ticket);
      runPhase("push-fix", mode, "20", ticket);
      expect(remoteLog()).toEqual(["FAC-42: x", "init"]);
      expect(curlCalls()).toContain("issueAddLabel");
      expect(readFileSync(join(fake, "gh.args"), "utf8").split("\n").slice(0, 5)).toEqual(["pr", "edit", "7", "--repo", "o/r"]);
      expect(readFileSync(join(fake, "gh.args"), "utf8")).toContain("needs-human");
      sh(`git checkout -q main && git branch -qD ${BRANCH} && git push -q origin --delete ${BRANCH}`, work);
      writeFileSync(join(fake, "curl.args"), "");
      rmSync(join(fake, "gh.args"), { force: true });
    }
  });

  it("FX7. the fix job died (no run log): the PR and the ticket get needs-human, and the step fails", () => {
    const p = runPhase("push-fix", "ok", "20", fixTicket("x"));
    expect(p.status).not.toBe(0);
    expect(p.stderr).toContain("fix job did not finish");
    expect(readFileSync(join(fake, "gh.args"), "utf8")).toContain("needs-human");
    expect(curlCalls()).toContain("issueAddLabel");
  });

  it("FX5. needs-human labels the ticket and touches nothing else", () => {
    const p = runPhase("needs-human", "ok", "20", fixTicket("x"));
    expect(p.status).toBe(0);
    const calls = curlCalls();
    expect(calls).toContain("issueAddLabel");
    expect(calls).not.toContain("commentCreate");
    expect(existsSync(join(fake, "claude.args"))).toBe(false);
    expect(existsSync(join(fake, "gh.args"))).toBe(false);
  });

  it("FX6. the fixing agent's environment has no GitHub or Linear token", () => {
    runPhase("fix", "ok", "20", fixTicket(prBranch()));
    const env = readFileSync(join(fake, "claude.env"), "utf8");
    for (const v of ["LINEAR_API_KEY", "GH_TOKEN", "GITHUB_TOKEN", "APP_TOKEN"]) expect(env).not.toMatch(new RegExp(`^${v}=`, "m"));
  });
});
