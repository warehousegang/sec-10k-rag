// Decides whether an agent PR may get auto-merge (FAC-5). Used by .github/workflows/automerge.yml.
// Ported from warehousegang/factory-dashboard; only the repo name and the path lists differ.
// Usage: echo '<GitHub JSON, see GithubPr>' | npx tsx factory/protected-paths.ts
// Prints a Decision as JSON. Never reads or runs PR code: it only sees file names and line counts.
import { readFileSync } from "node:fs";
import { pathToFileURL } from "node:url";
import { LIMIT, codeLines } from "./pr-size";

export const HOME_REPO = "warehousegang/sec-10k-rag";
export const NEEDS_HUMAN = "needs-human";
const AGENT_BRANCH = /^fac-/;

export type ChangedFile = {
  path: string;
  previousPath?: string;
  status: string;
  additions: number;
  deletions: number;
};
export type Review = "success" | "pending" | "missing" | "skipped" | "failure" | "neutral" | "cancelled";
export type PrInfo = {
  headRef: string;
  headRepo: string;
  isDraft: boolean;
  labels: string[];
  review: Review;
  files: ChangedFile[];
};
// enable: turn auto-merge on (GitHub still waits for every required check).
// disable: make sure auto-merge is off. skip: not an agent PR from this repo; touch nothing.
export type Decision = { action: "enable" | "disable" | "skip"; needsHuman: boolean; reasons: string[] };

// The source of truth for protected paths in sec-10k-rag. docs/review-checklist.md item 6 and
// rule 4 in CLAUDE.md / AGENTS.md list the same paths.
const PROTECTED_NAMES = new Set(["claude.md", "agents.md"]);
// .github/ and factory/ are the swarm itself and run in Actions with secrets. Retrieval, ingest,
// answering, the spend guard and the eval sets decide answer quality, spend and the published
// numbers, so a human changes them.
const PROTECTED_DIRS = [
  ".github/",
  "factory/",
  "scripts/",
  "eval/",
  "src/tenk/retrieval/",
  "src/tenk/ingest/",
  "src/tenk/eval/",
];
const PROTECTED_FILES = new Set([
  "docs/review-checklist.md",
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
]);
const TEST_FILE = [/(^|\/)[^/]*\.(test|spec)\.[^/]+$/, /^e2e\//, /^tests\//];

export function isProtected(path: string): boolean {
  const name = path.split("/").pop() ?? "";
  return (
    PROTECTED_DIRS.some((dir) => path.startsWith(dir)) ||
    PROTECTED_FILES.has(path) ||
    PROTECTED_NAMES.has(name.toLowerCase())
  );
}

function isTest(path: string): boolean {
  return TEST_FILE.some((re) => re.test(path));
}

// Protected path (old or new name), or an existing test that loses lines, is deleted,
// or is renamed to a non-test name. Pure additions to tests are fine.
export function isProtectedChange(f: ChangedFile): boolean {
  if (isProtected(f.path) || (f.previousPath !== undefined && isProtected(f.previousPath))) return true;
  const old = f.previousPath ?? f.path;
  if (f.status === "added" || !isTest(old)) return false;
  return f.deletions > 0 || f.status === "removed" || !isTest(f.path);
}

export function decide(pr: PrInfo): Decision {
  if (!AGENT_BRANCH.test(pr.headRef)) return { action: "skip", needsHuman: false, reasons: ["not an agent branch"] };
  if (pr.headRepo !== HOME_REPO) return { action: "skip", needsHuman: false, reasons: [`head repo is not ${HOME_REPO}`] };

  const human = pr.files.filter(isProtectedChange).map((f) => `protected: ${f.path}`);
  const lines = codeLines(pr.files);
  if (lines > LIMIT) human.push(`${lines} code lines (limit ${LIMIT})`);

  const reasons = [...human];
  if (pr.labels.includes(NEEDS_HUMAN)) reasons.push(`labelled ${NEEDS_HUMAN}`);
  if (pr.isDraft) reasons.push("draft");
  if (!["success", "pending", "missing"].includes(pr.review)) reasons.push(`review ${pr.review}`);

  return { action: reasons.length ? "disable" : "enable", needsHuman: human.length > 0, reasons };
}

type GithubFile = { filename: string; previous_filename?: string; status: string; additions: number; deletions: number };
type CheckRun = { status: string; conclusion: string | null } | null;
export type GithubPr = Omit<PrInfo, "review" | "files"> & { review: CheckRun; files: GithubFile[] };

function reviewState(run: CheckRun): Review {
  if (!run) return "missing";
  if (run.status !== "completed") return "pending";
  const c = run.conclusion ?? "";
  return (["success", "skipped", "neutral", "cancelled"] as const).find((s) => s === c) ?? "failure";
}

export function fromGithub(raw: GithubPr): PrInfo {
  return {
    ...raw,
    review: reviewState(raw.review),
    files: raw.files.map((f) => ({
      path: f.filename,
      ...(f.previous_filename ? { previousPath: f.previous_filename } : {}),
      status: f.status,
      additions: f.additions,
      deletions: f.deletions,
    })),
  };
}

if (import.meta.url === pathToFileURL(process.argv[1] ?? "").href) {
  console.log(JSON.stringify(decide(fromGithub(JSON.parse(readFileSync(0, "utf8"))))));
}
