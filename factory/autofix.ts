// Decides whether an agent PR whose review check failed goes back to an agent (autofix), and builds that
// agent's input: the ticket plus the review's must-fix findings. Used by .github/workflows/autofix.yml,
// which checks this script out from main and never runs PR code in the job that has a write token.
// Usage: GH_TOKEN=… LINEAR_API_KEY=… OUT_DIR=… npx tsx factory/autofix.ts   (reads the workflow_run event)
// Writes OUT_DIR/fix-input.json and action=fix|needs-human|skip to GITHUB_OUTPUT. Never logs a key.
import { appendFileSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { pathToFileURL } from "node:url";
import { ticketFromBranch } from "./linear-done";

export const MAX_ROUNDS = 2;
// Hard limit on agent fixes per rolling 24 hours, checked before the agent starts. The night cap in
// night-spend.ts only counts spend after the fact and only between 6 p.m. and 6 a.m.; this bounds
// autofix spend at any hour. Repo variable AUTOFIX_DAILY_LIMIT overrides it.
export const DEFAULT_DAILY_LIMIT = 6;
const REVIEW_BOT = "github-actions[bot]";
const MUST_FIX = /^\[item \d+ · [^\]]* · must-fix\]/;
const ROUND_COMMIT = /^FAC-\d+: autofix round \d+/;
const MAX_FINDINGS_CHARS = 8000;

export type ReviewComment = {
  body: string;
  path: string;
  line: number | null;
  original_line?: number | null;
  created_at: string;
  user: { login: string } | null;
};

export type Situation = {
  conclusion: string;
  event: string;
  headBranch: string;
  headRepo: string;
  repo: string;
  prNumber: number | null;
  labels: string[];
  rounds: number;
  findings: string[];
  fixesLast24h: number;
  dailyLimit: number;
};

export type Decision = { action: "fix" | "needs-human" | "skip"; reason: string; round?: number };

// Must-fix inline comments the review bot posted during this review run, as "- path:line text".
export function mustFixFindings(comments: ReviewComment[], since: string): string[] {
  const start = Date.parse(since);
  return comments
    .filter((c) => c.user?.login === REVIEW_BOT && Date.parse(c.created_at) >= start && MUST_FIX.test(c.body))
    .map((c) => `- ${c.path}:${c.line ?? c.original_line ?? "?"} ${c.body.replace(/\s+/g, " ").trim()}`);
}

// Autofix rounds already pushed to the PR, counted from their commit messages.
export function roundsSoFar(commitMessages: string[]): number {
  return commitMessages.filter((m) => ROUND_COMMIT.test(m)).length;
}

export function decide(s: Situation): Decision {
  const skip = (reason: string): Decision => ({ action: "skip", reason });
  if (s.conclusion !== "failure") return skip(`review ${s.conclusion}`);
  if (s.event !== "pull_request") return skip(`event ${s.event}`);
  if (!/^fac-\d+-./.test(s.headBranch)) return skip("not an agent branch");
  if (s.headRepo !== s.repo) return skip("head repo is a fork");
  if (s.prNumber === null) return skip("no open PR for the branch");
  if (s.labels.includes("needs-human")) return skip("already needs-human");
  if (s.rounds >= MAX_ROUNDS) return { action: "needs-human", reason: `still blocked after ${s.rounds} autofix rounds` };
  // A failed review with no must-fix comment (a crash, a turn limit) gives an agent nothing to fix.
  if (s.findings.length === 0) return { action: "needs-human", reason: "review failed without must-fix findings" };
  if (s.fixesLast24h >= s.dailyLimit) {
    return { action: "needs-human", reason: `autofix limit reached: ${s.fixesLast24h} fixes in the last 24 hours (limit ${s.dailyLimit})` };
  }
  return { action: "fix", reason: `autofix round ${s.rounds + 1} of ${MAX_ROUNDS}`, round: s.rounds + 1 };
}

export function dailyLimitFrom(value: string | undefined): number {
  if (value === undefined || value === "") return DEFAULT_DAILY_LIMIT;
  const n = Number(value);
  if (!Number.isInteger(n) || n < 0) throw new Error(`AUTOFIX_DAILY_LIMIT must be a whole number, got "${value}"`);
  return n;
}

// Autofix runs in the last 24 hours whose fix job actually ran (not skipped), this run excluded.
export function countFixes(jobsByRun: { name: string; conclusion: string | null; status: string }[][]): number {
  return jobsByRun.filter((jobs) => jobs.some((j) => j.name === "fix" && j.conclusion !== "skipped" && (j.status !== "completed" || j.conclusion !== null))).length;
}

export function findingsText(findings: string[]): string {
  const text = findings.join("\n");
  return text.length > MAX_FINDINGS_CHARS ? `${text.slice(0, MAX_FINDINGS_CHARS)}\n(truncated)` : text;
}

/* v8 ignore start -- talks to GitHub and Linear; covered by the workflow */
type Fetch = typeof fetch;

async function gh<T>(path: string, token: string, fetchImpl: Fetch): Promise<T> {
  const res = await fetchImpl(`https://api.github.com/${path}`, {
    headers: { Authorization: `Bearer ${token}`, Accept: "application/vnd.github+json" },
  });
  if (!res.ok) throw new Error(`GitHub API error (HTTP ${res.status}) for ${path.split("?")[0]}`);
  return (await res.json()) as T;
}

async function ghAll<T>(path: string, token: string, fetchImpl: Fetch): Promise<T[]> {
  const out: T[] = [];
  for (let page = 1; page <= 10; page++) {
    const batch = await gh<T[]>(`${path}${path.includes("?") ? "&" : "?"}per_page=100&page=${page}`, token, fetchImpl);
    out.push(...batch);
    if (batch.length < 100) break;
  }
  return out;
}

async function linearIssue(id: string, apiKey: string, fetchImpl: Fetch) {
  const res = await fetchImpl("https://api.linear.app/graphql", {
    method: "POST",
    headers: { Authorization: apiKey, "Content-Type": "application/json" },
    body: JSON.stringify({
      query: "query($id: String!) { issue(id: $id) { identifier number title url description } }",
      variables: { id },
    }),
  });
  const json = res.ok ? await res.json().catch(() => null) : null;
  if (!json || json.errors || !json.data?.issue) throw new Error(`Linear API error (HTTP ${res.status})`);
  return json.data.issue as { identifier: string; number: number; title: string; url: string; description: string | null };
}

type RunEvent = {
  repository: { full_name: string };
  workflow_run: {
    conclusion: string;
    event: string;
    head_branch: string;
    head_sha: string;
    run_started_at: string;
    head_repository: { full_name: string } | null;
    pull_requests: { number: number }[];
  };
};

export async function main(env: Record<string, string | undefined>, fetchImpl: Fetch = fetch): Promise<Decision> {
  const ev = JSON.parse(readFileSync(env.GITHUB_EVENT_PATH ?? "", "utf8")) as RunEvent;
  const run = ev.workflow_run;
  const repo = ev.repository.full_name;
  const token = env.GH_TOKEN ?? "";
  let prNumber: number | null = run.pull_requests[0]?.number ?? null;
  if (prNumber === null && run.head_branch) {
    const owner = repo.split("/")[0];
    const open = await gh<{ number: number }[]>(`repos/${repo}/pulls?state=open&head=${owner}:${run.head_branch}`, token, fetchImpl);
    prNumber = open[0]?.number ?? null;
  }
  let labels: string[] = [];
  let rounds = 0;
  let findings: string[] = [];
  if (prNumber !== null) {
    const pr = await gh<{ labels: { name: string }[]; state: string }>(`repos/${repo}/pulls/${prNumber}`, token, fetchImpl);
    if (pr.state !== "open") prNumber = null;
    labels = pr.labels.map((l) => l.name);
    const commits = await ghAll<{ commit: { message: string } }>(`repos/${repo}/pulls/${prNumber ?? 0}/commits`, token, fetchImpl).catch(() => []);
    rounds = roundsSoFar(commits.map((c) => c.commit.message));
    const comments = await ghAll<ReviewComment>(`repos/${repo}/pulls/${prNumber ?? 0}/comments`, token, fetchImpl).catch(() => []);
    findings = mustFixFindings(comments, run.run_started_at);
  }
  const dailyLimit = dailyLimitFrom(env.AUTOFIX_DAILY_LIMIT);
  let fixesLast24h = 0;
  if (prNumber !== null && run.conclusion === "failure") {
    const since = new Date(Date.now() - 24 * 3600 * 1000).toISOString();
    const runs: { id: number }[] = [];
    for (let page = 1; page <= 10; page++) {
      const batch = await gh<{ workflow_runs: { id: number }[] }>(
        `repos/${repo}/actions/workflows/autofix.yml/runs?per_page=100&page=${page}&created=>=${since}`,
        token,
        fetchImpl,
      );
      runs.push(...batch.workflow_runs);
      if (batch.workflow_runs.length < 100) break;
    }
    const others = runs.filter((r) => String(r.id) !== env.GITHUB_RUN_ID);
    const jobsByRun = await Promise.all(
      others.map((r) =>
        gh<{ jobs: { name: string; conclusion: string | null; status: string }[] }>(`repos/${repo}/actions/runs/${r.id}/jobs`, token, fetchImpl).then((j) => j.jobs),
      ),
    );
    fixesLast24h = countFixes(jobsByRun);
  }
  const d = decide({
    conclusion: run.conclusion,
    event: run.event,
    headBranch: run.head_branch,
    headRepo: run.head_repository?.full_name ?? "",
    repo,
    prNumber,
    labels,
    rounds,
    findings,
    fixesLast24h,
    dailyLimit,
  });
  console.log(`${d.action}: ${d.reason}`);
  if (d.action !== "skip") {
    const id = ticketFromBranch(run.head_branch);
    if (!id) throw new Error(`branch ${run.head_branch} is not fac-<number>-…`);
    const issue = await linearIssue(id, env.LINEAR_API_KEY ?? "", fetchImpl);
    const out = env.OUT_DIR ?? ".";
    mkdirSync(out, { recursive: true });
    writeFileSync(
      join(out, "fix-input.json"),
      JSON.stringify({
        identifier: issue.identifier,
        number: issue.number,
        title: issue.title,
        url: issue.url,
        description: issue.description ?? "",
        branch: run.head_branch,
        headSha: run.head_sha,
        pr: prNumber,
        round: d.round ?? rounds,
        reason: d.reason,
        findings: findingsText(findings),
      }),
    );
  }
  if (env.GITHUB_OUTPUT) appendFileSync(env.GITHUB_OUTPUT, `action=${d.action}\npr=${prNumber ?? ""}\n`);
  return d;
}

if (import.meta.url === pathToFileURL(process.argv[1] ?? "").href) {
  await main(process.env).catch((e: Error) => {
    console.error(`::error::${e.message}`);
    process.exit(1);
  });
}
/* v8 ignore stop */
