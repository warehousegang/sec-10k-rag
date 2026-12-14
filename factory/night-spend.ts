// Decides whether Nightly runs another batch tonight (FAC-9): only while tonight's spend is under
// NIGHT_CAP_USD (repo variable, default 5), agent-ready-10k tickets remain, and it is night in Detroit
// (6 p.m. to 6 a.m.). Spend = run-log costs (agent and autofix) since 6 p.m. + $0.50 per review run
// (each PR opened and each autofix pushed starts one), since the review check doesn't log its cost.
// Used by the next job in .github/workflows/nightly.yml.
import { execFileSync } from "node:child_process";
import { appendFileSync, existsSync, mkdtempSync, readFileSync, readdirSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { pathToFileURL } from "node:url";
import { fetchIssues, pickTickets } from "./pick-tickets";

export type NightInput = { logs: { total_cost_usd: number | null; status: string }[]; now: Date; capUsd: number; remaining: number };
export type Decision = { dispatch: boolean; reason: string; spend: number; prsOpened: number };

const TZ = "America/Detroit";
const REVIEW_ESTIMATE_USD = 0.5;
const DEFAULT_CAP_USD = 5; // this repo's own nightly cap; the dashboard swarm keeps its $10

function local(d: Date) {
  const parts = new Intl.DateTimeFormat("en-US", { timeZone: TZ, year: "numeric", month: "numeric", day: "numeric", hour: "numeric", hourCycle: "h23" })
    .formatToParts(d);
  const n = (t: string) => Number(parts.find((p) => p.type === t)?.value);
  return { y: n("year"), m: n("month"), d: n("day"), h: n("hour") };
}

// The most recent 6 p.m. in Detroit (EST or EDT) at or before `now`.
export function nightStart(now: Date): Date {
  const l = local(now);
  const day = new Date(Date.UTC(l.y, l.m - 1, l.h >= 18 ? l.d : l.d - 1));
  for (const offset of [4, 5]) {
    const t = new Date(Date.UTC(day.getUTCFullYear(), day.getUTCMonth(), day.getUTCDate(), 18 + offset));
    const c = local(t);
    if (c.h === 18 && c.d === day.getUTCDate()) return t;
  }
  throw new Error("no 6 p.m. in America/Detroit"); // unreachable: Detroit is UTC-4 or UTC-5
}

export function sinceNightStart<T extends { createdAt: string }>(runs: T[], now: Date): T[] {
  const start = nightStart(now).getTime();
  return runs.filter((r) => Date.parse(r.createdAt) >= start);
}

// Runs of one workflow, from `call` (gh api … --jq, one JSON object per line). A workflow that doesn't
// exist on main yet (404, e.g. autofix.yml before FAC-8 lands) has no runs; any other error is thrown.
export function listRuns(workflow: string, call: () => string): { id: number; createdAt: string }[] {
  let out: string;
  try {
    out = call();
  } catch (err) {
    if (/HTTP 404|Not Found/.test(err instanceof Error ? err.message : String(err))) return [];
    throw err;
  }
  return out.split("\n").filter(Boolean).map((l) => JSON.parse(l));
}

export function capFrom(value: string | undefined): number {
  if (value === undefined || value === "") return DEFAULT_CAP_USD;
  const cap = Number(value);
  if (!Number.isFinite(cap) || cap <= 0) throw new Error(`NIGHT_CAP_USD must be a positive number of dollars, got "${value}"`);
  return cap;
}

export function decide(i: NightInput): Decision {
  const prsOpened = i.logs.filter((l) => l.status === "pr-opened").length;
  const reviews = prsOpened + i.logs.filter((l) => l.status === "fix-pushed").length;
  const raw = i.logs.reduce((sum, l) => sum + (l.total_cost_usd ?? 0), 0) + reviews * REVIEW_ESTIMATE_USD;
  const spend = Math.round(raw * 100) / 100;
  const h = local(i.now).h;
  const stop = (reason: string): Decision => ({ dispatch: false, reason, spend, prsOpened });
  if (h >= 6 && h < 18) return stop("stop: after 6 a.m.");
  if (spend >= i.capUsd) return stop("stop: cap reached");
  if (i.remaining === 0) return stop("stop: queue empty");
  return { dispatch: true, reason: `continue: under cap, ${i.remaining} tickets left`, spend, prsOpened };
}

export function summary(d: Decision, capUsd: number): string {
  return [
    "## Next batch",
    "",
    "| | |",
    "| --- | --- |",
    `| Tickets done tonight (PRs opened) | ${d.prsOpened} |`,
    `| Spend so far | $${d.spend.toFixed(2)} of $${capUsd.toFixed(2)} |`,
    `| Decision | ${d.reason} |`,
    "",
  ].join("\n");
}

// Run logs (run-log.json) anywhere under dir. A missing folder or an unreadable log counts as no logs.
export function runLogs(dir: string): NightInput["logs"] {
  if (!existsSync(dir)) return []; // a run whose build jobs didn't run has no logs to read
  return readdirSync(dir, { recursive: true, encoding: "utf8" })
    .filter((f) => f.endsWith("run-log.json"))
    .flatMap((f) => {
      try {
        return [JSON.parse(readFileSync(join(dir, f), "utf8"))];
      } catch {
        return [];
      }
    });
}

/* v8 ignore start -- talks to GitHub and Linear; covered by the workflow's manual run */

if (import.meta.url === pathToFileURL(process.argv[1] ?? "").href) {
  const env = (k: string) => process.env[k] ?? "";
  const now = new Date();
  const capUsd = capFrom(process.env.NIGHT_CAP_USD);
  const dir = mkdtempSync(join(tmpdir(), "night-"));
  const since = nightStart(now).toISOString();
  for (const wf of ["nightly.yml", "autofix.yml"]) {
    const runs = listRuns(wf, () => execFileSync("gh", ["api", "--paginate", `repos/${env("GITHUB_REPOSITORY")}/actions/workflows/${wf}/runs?per_page=100&created=>=${since}`,
      "--jq", ".workflow_runs[] | {id, createdAt: .created_at}"], { encoding: "utf8", stdio: ["ignore", "pipe", "pipe"] }));
    for (const r of sinceNightStart(runs, now).filter((x) => String(x.id) !== env("GITHUB_RUN_ID"))) {
      try {
        execFileSync("gh", ["run", "download", String(r.id), "-R", env("GITHUB_REPOSITORY"), "-p", "run-log-fac-*", "-D", join(dir, String(r.id))], { stdio: "ignore" });
      } catch {
        // a run with no run logs (nothing picked, or still uploading)
      }
    }
  }
  const logs = [...runLogs(dir), ...(env("LOCAL_LOGS") ? runLogs(env("LOCAL_LOGS")) : [])];
  const remaining = pickTickets(await fetchIssues(env("LINEAR_API_KEY")), 100).length;
  const d = decide({ logs, now, capUsd, remaining });
  if (env("GITHUB_OUTPUT")) appendFileSync(env("GITHUB_OUTPUT"), `dispatch=${d.dispatch}\n`);
  if (env("GITHUB_STEP_SUMMARY")) appendFileSync(env("GITHUB_STEP_SUMMARY"), summary(d, capUsd));
  console.log(summary(d, capUsd));
}
/* v8 ignore stop */
