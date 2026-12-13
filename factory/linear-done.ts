// Moves a FAC ticket to Done in Linear when its agent PR merges (FAC-42). Used by
// .github/workflows/linear-done.yml, which checks this script out from main and never runs PR code.
// Usage: LINEAR_API_KEY=… npx tsx factory/linear-done.ts   (reads the pull_request event at GITHUB_EVENT_PATH)
// The key goes only in the Authorization header. Errors never include response bodies, so no secret is logged.
import { readFileSync } from "node:fs";
import { pathToFileURL } from "node:url";

export type PrEvent = {
  repository: { full_name: string };
  pull_request: {
    number: number;
    html_url: string;
    merged: boolean;
    base: { ref: string };
    head: { ref: string; repo: { full_name: string } | null };
  };
};

type Opts = { apiKey: string; fetchImpl?: typeof fetch; log?: (s: string) => void };

export function ticketFromBranch(ref: string): string | null {
  const m = ref.match(/^fac-(\d+)-./);
  return m ? `FAC-${m[1]}` : null;
}

async function linear(opts: Opts, query: string, variables: Record<string, unknown>) {
  const res = await (opts.fetchImpl ?? fetch)("https://api.linear.app/graphql", {
    method: "POST",
    headers: { Authorization: opts.apiKey, "Content-Type": "application/json" },
    body: JSON.stringify({ query, variables }),
  });
  const json = res.ok ? await res.json().catch(() => null) : null;
  if (!json || json.errors || !json.data) throw new Error(`Linear API error (HTTP ${res.status})`);
  return json.data;
}

const ISSUE = `query($id: String!) {
  issue(id: $id) { id state { type }
    team { states(filter: { name: { eq: "Done" }, type: { eq: "completed" } }) { nodes { id } } } }
}`;
const UPDATE = `mutation($id: String!, $stateId: String!) { issueUpdate(id: $id, input: { stateId: $stateId }) { success } }`;
const COMMENT = `mutation($id: String!, $body: String!) { commentCreate(input: { issueId: $id, body: $body }) { success } }`;

export async function run(event: PrEvent, opts: Opts): Promise<string> {
  const log = opts.log ?? console.log;
  const pr = event.pull_request;
  const id = ticketFromBranch(pr.head.ref);
  let skip = "";
  if (!pr.merged) skip = "closed without merging";
  else if (pr.base.ref !== "main") skip = `base is ${pr.base.ref}, not main`;
  else if (pr.head.repo?.full_name !== event.repository.full_name) skip = "head repo is a fork";
  else if (!id) skip = `branch ${pr.head.ref} is not fac-<number>-…`;
  if (skip) {
    log(`skip: ${skip}`);
    return `skip: ${skip}`;
  }
  if (!opts.apiKey) throw new Error("LINEAR_API_KEY is not set");

  const { issue } = await linear(opts, ISSUE, { id });
  if (!issue) throw new Error(`Linear: ${id} not found`);
  if (["completed", "canceled"].includes(issue.state.type)) {
    log(`${id} already ${issue.state.type}; nothing to do`);
    return `${id} already ${issue.state.type}`;
  }
  const done = issue.team.states.nodes[0]?.id;
  if (!done) throw new Error(`Linear: no Done state (type completed) in ${id}'s team`);

  const moved = await linear(opts, UPDATE, { id, stateId: done });
  if (!moved.issueUpdate?.success) throw new Error(`Linear: moving ${id} to Done failed`);
  const commented = await linear(opts, COMMENT, { id, body: `Merged in PR #${pr.number}: ${pr.html_url}` });
  if (!commented.commentCreate?.success) throw new Error(`Linear: commenting on ${id} failed`);
  log(`${id} moved to Done`);
  return `${id} moved to Done`;
}

if (import.meta.url === pathToFileURL(process.argv[1] ?? "").href) {
  const event = JSON.parse(readFileSync(process.env.GITHUB_EVENT_PATH ?? "", "utf8")) as PrEvent;
  await run(event, { apiKey: process.env.LINEAR_API_KEY ?? "" }).catch((e: Error) => {
    console.error(`::error::${e.message}`);
    process.exit(1);
  });
}
