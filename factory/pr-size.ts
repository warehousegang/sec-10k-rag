// PR size rule: a PR may change at most 400 code lines (additions + deletions).
// Not counted: tests (`*.test.*`, `*.spec.*`, `tests/**`), lock files (`package-lock.json`, `uv.lock`)
// and recorded eval output (`eval/results/**`).
// Usage: git diff --numstat origin/main...HEAD | npx tsx factory/pr-size.ts
import { readFileSync } from "node:fs";
import { pathToFileURL } from "node:url";

export const LIMIT = 400;

export type FileChange = { path: string; additions: number; deletions: number };

const EXCLUDED = [
  /(^|\/)[^/]*\.(test|spec)\.[^/]+$/,
  /^e2e\//,
  /^tests\//,
  /(^|\/)package-lock\.json$/,
  /^uv\.lock$/,
  /^eval\/results\//,
];

export function isCounted(path: string): boolean {
  return !EXCLUDED.some((re) => re.test(path));
}

export function codeLines(files: FileChange[]): number {
  return files.filter((f) => isCounted(f.path)).reduce((n, f) => n + f.additions + f.deletions, 0);
}

export function isOverLimit(lines: number): boolean {
  return lines > LIMIT;
}

// Renames show as `dir/{old => new}/file` or `old => new`; use the new path.
function newPath(raw: string): string {
  return raw.replace(/\{[^{}]* => ([^{}]*)\}/g, "$1").replace(/^.* => /, "").replace(/\/\//g, "/");
}

export function parseNumstat(text: string): FileChange[] {
  return text
    .split("\n")
    .filter((line) => line.trim() !== "")
    .map((line) => {
      const [add, del, ...rest] = line.split("\t");
      const num = (s: string) => (s === "-" ? 0 : Number(s));
      return { path: newPath(rest.join("\t")), additions: num(add), deletions: num(del) };
    });
}

if (import.meta.url === pathToFileURL(process.argv[1] ?? "").href) {
  const lines = codeLines(parseNumstat(readFileSync(0, "utf8")));
  console.log(`code lines changed: ${lines} (limit ${LIMIT})`);
  if (isOverLimit(lines)) process.exit(1);
}
