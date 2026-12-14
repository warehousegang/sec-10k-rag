// Picks up to N FAC tickets labelled agent-ready-10k from Linear for the nightly build matrix.
// Ported from warehousegang/factory-dashboard. That repo's swarm picks `agent-ready`; this one picks
// only READY_LABEL, so each swarm builds only its own repo's tickets.
import { appendFileSync, writeFileSync } from "node:fs";
import { pathToFileURL } from "node:url";

export type Issue = {
  identifier: string;
  number: number;
  title: string;
  url: string;
  description: string;
  createdAt: string;
  state: string;
  labels: string[];
  blockerStates: string[]; // state types of issues that block this one
};

export type Picked = Pick<Issue, "identifier" | "number" | "title" | "url" | "description"> & {
  branch: string;
  prBody: string;
};

export const READY_LABEL = "agent-ready-10k";
const PICKABLE_STATES = ["Todo", "Backlog"];
const NEVER_PICK = ["scenario-4", "needs-human"];
const CLOSED = ["completed", "canceled", "duplicate"];

// Tests that belong with an allowed path. Python: `src/tenk/a.py` -> `tests/test_a.py`.
// TypeScript under web/src/ or factory/ (where Vitest runs): `a.ts` -> `a.test.ts`, a folder ->
// `folder/**/*.test.ts`. Nothing for .tsx, other files or tests.
function colocatedTests(path: string): string[] {
  const py = path.match(/^src\/tenk\/(?:.*\/)?([^/]+)\.py$/);
  if (py) return py[1] === "__init__" ? [] : [`tests/test_${py[1]}.py`];
  if (!/^(src|scripts|web\/src|factory)\//.test(path) || /\.(test|spec)\.ts$/.test(path)) return [];
  if (path.endsWith(".ts")) return [path.replace(/\.ts$/, ".test.ts")];
  if (/\.[^/]+$/.test(path)) return [];
  return [`${path}/**/*.test.ts`];
}

// Only backticked text with a / or a file extension is a path (FAC-36): a note like
// "the `latest-run-ticket` test ID" must not widen the contract.
const looksLikePath = (text: string) => text.includes("/") || /\.[A-Za-z0-9]+$/.test(text);

// Backticked paths, plus the unit tests next to each. Ticket wording like "tests and `e2e/x.spec.ts`"
// therefore allows the tests without listing them.
export function allowedPaths(description: string): string[] {
  const line = description.match(/\*\*Allowed paths:\*\*(.*)/)?.[1] ?? "";
  const paths = [...line.matchAll(/`([^`]+)`/g)]
    .map((m) => m[1])
    .filter(looksLikePath)
    .map((p) => p.split("*")[0].replace(/^\.\//, "").replace(/\/$/, ""));
  return [...new Set([...paths, ...paths.flatMap(colocatedTests)])];
}

function overlaps(a: string[], b: string[]): boolean {
  const inside = (x: string, y: string) => x === y || x.startsWith(`${y}/`) || y === "";
  return a.some((x) => b.some((y) => inside(x, y) || inside(y, x)));
}

// The Acceptance heading starts a line: `**Acceptance**`, `**Acceptance:**` or `## Acceptance`.
// The section ends at the next `**Test command|Forbidden|Evidence` line or markdown heading.
function acceptance(description: string): string {
  const start = description.match(/^(?:\*\*Acceptance:?\*\*:?|#{2,3} +Acceptance:?)[ \t]*/m);
  if (start?.index === undefined) return "";
  const rest = description.slice(start.index + start[0].length);
  return rest.split(/\n(?:\*\*(?:Test command|Forbidden|Evidence)|#{1,3} )/)[0].trim();
}

function prBody(i: Issue): string {
  const testCommand = i.description.match(/\*\*Test command:\*\*(.*)/)?.[1].trim() ?? "`npm test`";
  return [
    "## Task contract",
    "",
    `- **Task:** ${i.identifier}: ${i.title} (${i.url})`,
    `- **Allowed paths:** ${allowedPaths(i.description).map((p) => `\`${p}\``).join(", ")}`,
    `- **Acceptance:**\n\n${acceptance(i.description)}\n`,
    `- **Test command:** ${testCommand}`,
    // run-agent.sh publish replaces the marker with the agent's EVIDENCE.md.
    "- **Evidence:**",
    "",
    "<!-- agent-evidence -->",
    "",
    "Opened by the nightly agent. 🤖",
  ].join("\n");
}

const slug = (title: string) =>
  title.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+/, "").slice(0, 40).replace(/-+$/, "");

export function pickTickets(issues: Issue[], n: number): Picked[] {
  const picked: { issue: Issue; paths: string[] }[] = [];
  const eligible = issues
    .filter((i) => i.labels.includes(READY_LABEL) && !i.labels.some((l) => NEVER_PICK.includes(l)))
    .filter((i) => PICKABLE_STATES.includes(i.state))
    .filter((i) => i.blockerStates.every((s) => CLOSED.includes(s)))
    .sort((a, b) => a.createdAt.localeCompare(b.createdAt));
  for (const issue of eligible) {
    if (picked.length >= n) break;
    const paths = allowedPaths(issue.description);
    if (paths.length === 0 || picked.some((p) => overlaps(p.paths, paths))) continue;
    picked.push({ issue, paths });
  }
  return picked.map(({ issue: i }) => ({
    identifier: i.identifier,
    number: i.number,
    title: i.title,
    url: i.url,
    description: i.description,
    branch: `fac-${i.number}-${slug(i.title)}`,
    prBody: prBody(i),
  }));
}

const QUERY = `query {
  issues(first: 100, filter: { team: { key: { eq: "FAC" } }, labels: { name: { eq: "${READY_LABEL}" } } }) {
    nodes { identifier number title url description createdAt state { name }
      labels { nodes { name } } inverseRelations { nodes { type issue { state { type } } } } }
  }
}`;

type Node = {
  identifier: string; number: number; title: string; url: string; description: string | null; createdAt: string;
  state: { name: string }; labels: { nodes: { name: string }[] };
  inverseRelations: { nodes: { type: string; issue: { state: { type: string } } }[] };
};

export async function fetchIssues(apiKey: string, fetchImpl: typeof fetch = fetch): Promise<Issue[]> {
  const res = await fetchImpl("https://api.linear.app/graphql", {
    method: "POST",
    headers: { Authorization: apiKey, "Content-Type": "application/json" },
    body: JSON.stringify({ query: QUERY }),
  });
  const json = res.ok ? await res.json() : null;
  if (!json || json.errors || !json.data) throw new Error(`Linear API error (HTTP ${res.status})`);
  return (json.data.issues.nodes as Node[]).map((n) => ({
    identifier: n.identifier,
    number: n.number,
    title: n.title,
    url: n.url,
    description: n.description ?? "",
    createdAt: n.createdAt,
    state: n.state.name,
    labels: n.labels.nodes.map((l) => l.name),
    blockerStates: n.inverseRelations.nodes.filter((r) => r.type === "blocks").map((r) => r.issue.state.type),
  }));
}

// The full tickets go to a file (uploaded as an artifact); the job output carries only ids. GitHub drops a
// job output that contains any secret's value, so ticket text in the output could silently stop a night.
export function slim(matrix: Picked[]): Pick<Picked, "identifier" | "number">[] {
  return matrix.map(({ identifier, number }) => ({ identifier, number }));
}

export async function run(opts: { apiKey: string; n: number; fetchImpl?: typeof fetch; log?: (s: string) => void }) {
  const log = opts.log ?? console.log;
  const matrix = pickTickets(await fetchIssues(opts.apiKey, opts.fetchImpl), opts.n);
  log(matrix.length === 0 ? "nothing to do" : `picked: ${matrix.map((t) => t.identifier).join(", ")}`);
  return { count: matrix.length, matrix };
}

if (import.meta.url === pathToFileURL(process.argv[1] ?? "").href) {
  const { count, matrix } = await run({ apiKey: process.env.LINEAR_API_KEY ?? "", n: Number(process.env.N ?? 6) });
  if (process.env.TICKETS_FILE) writeFileSync(process.env.TICKETS_FILE, JSON.stringify(matrix));
  if (process.env.GITHUB_OUTPUT) {
    appendFileSync(process.env.GITHUB_OUTPUT, `count=${count}\nmatrix=${JSON.stringify(slim(matrix))}\n`);
  }
}
