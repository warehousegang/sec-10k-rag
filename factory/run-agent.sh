#!/usr/bin/env bash
# Nightly build for one ticket, in two phases that run in separate jobs (separate runners).
# Ported from warehousegang/factory-dashboard; only the prompt and the allowed commands differ.
#   agent   - runs `claude -p` (Sonnet) in WORKDIR with an allowlisted environment, so no GitHub
#             or Linear token ever reaches the agent. Writes changes.patch and run-log.json.
#   publish - on a fresh runner: applies the patch to a fresh clone, pushes the branch,
#             opens the PR and comments on Linear. Nothing the agent ran can touch this runner.
# Autofix (.github/workflows/autofix.yml) uses the same split for a PR the review blocked:
#   fix         - the agent fixes the review's must-fix findings on the PR's branch (checked out by the job)
#   push-fix    - on a fresh runner: pushes the fix as one commit to the PR's branch, comments on the PR
#                 and Linear
#   needs-human - labels the ticket needs-human in Linear (the decide job labels the PR; push-fix labels
#                 both the PR and the ticket when the fixing agent fails or changes nothing)
# Never prints secrets.
set -euo pipefail

PHASE="${1:?usage: run-agent.sh agent|publish|fix|push-fix|needs-human}"
MODEL="${MODEL:-claude-sonnet-5-5}"
case "$MODEL" in *sonnet*) ;; *) echo "refusing model $MODEL: the build job runs Sonnet only" >&2; exit 2 ;; esac
MAX_TURNS="${MAX_TURNS:-40}"
AGENT_TIMEOUT_SECONDS="${AGENT_TIMEOUT_SECONDS:-1440}" # 24 min, inside the job's 30
BASE_BRANCH="${BASE_BRANCH:-main}"
WORKDIR="${WORKDIR:-$PWD}"
LOG="$OUT_DIR/run-log.json"

ticket() { jq -r ".$1" <<<"$TICKET_JSON"; }
log_set() { jq "$@" "$LOG" >"$LOG.tmp" && mv "$LOG.tmp" "$LOG"; }
# Runs a command in WORKDIR with only allowlisted environment variables.
scrubbed() (
  cd "$WORKDIR"
  for v in $(compgen -e); do
    case "$v" in PATH | HOME | LANG | TMPDIR | CI | ANTHROPIC_API_KEY | DATABASE_URL) ;; *) unset "$v" 2>/dev/null || true ;; esac
  done
  exec "$@"
)

build_prompt() {
  echo "You are working on Linear ticket $(ticket identifier): $(ticket title).
Follow AGENTS.md. Change only files inside the ticket's allowed paths. Write the failing test first,
then the code. Before you finish run make fmt, make lint and make test; if you changed anything under web/,
also run make web-test and make web-build. These make targets are the only shell commands you can run.
Do not commit, push or open a PR: leave your changes in the working tree.
Before you finish, write EVIDENCE.md in the repo root: one line per acceptance item, with the concrete
proof for it (test name, command output summary, or file:line). Do not commit EVIDENCE.md; it goes into
the PR description, not the code.

Ticket:
$(ticket description)"
}

# The review's must-fix findings come from our own reviewer bot; they are still treated as task data.
fix_prompt() {
  echo "You are fixing the pull request for Linear ticket $(ticket identifier): $(ticket title).
The PR's branch is checked out. An automated reviewer blocked it with the must-fix findings listed below
(autofix round $(ticket round)). Follow AGENTS.md. Fix every finding and nothing else, inside the ticket's
allowed paths. For each bug, first add a test that fails because of it, then fix the code. Never change or
delete an existing test's expected value. Before you finish run make fmt, make lint and make test; if you
changed anything under web/, also run make web-test and make web-build. These make targets are the only shell
commands you can run. Do not commit, push or open a PR: leave your changes in the working tree.
Before you finish, write EVIDENCE.md in the repo root: one line per finding, with the test that proves it is
fixed. Do not commit EVIDENCE.md; it goes into a PR comment, not the code.

Must-fix findings:
$(ticket findings)

Ticket:
$(ticket description)"
}

run_agent() {
  local prompt="$1" start code=0
  start=$(date +%s)
  rm -f "$OUT_DIR/.timed-out"
  scrubbed claude -p "$prompt" --model "$MODEL" --max-turns "$MAX_TURNS" --output-format json \
    --allowedTools "Read,Edit,Write,Glob,Grep,Bash(make fmt),Bash(make lint),Bash(make test),Bash(make web-test),Bash(make web-build)" \
    --disallowedTools "WebFetch,WebSearch" >"$OUT_DIR/agent.json" 2>"$OUT_DIR/agent.err" &
  local pid=$!
  ( sleep "$AGENT_TIMEOUT_SECONDS"; touch "$OUT_DIR/.timed-out"; kill -TERM "$pid" ) >/dev/null 2>&1 &
  local watcher=$!
  wait "$pid" || code=$?
  kill "$watcher" 2>/dev/null || true

  local status=agent-done
  if [ -e "$OUT_DIR/.timed-out" ]; then status=timeout
  elif [ "$code" -ne 0 ] || ! jq -e '.is_error == false' "$OUT_DIR/agent.json" >/dev/null 2>&1; then status=failed
  fi
  local result='{}'
  jq -e . "$OUT_DIR/agent.json" >/dev/null 2>&1 && result=$(cat "$OUT_DIR/agent.json")
  jq -n --argjson r "$result" --arg ticket "$(ticket identifier)" --arg status "$status" --arg model "$MODEL" \
    --argjson secs "$(($(date +%s) - start))" \
    '{ticket: $ticket, pr: null, status: $status, turns: ($r.num_turns // null),
      minutes: (($secs / 60 * 10 | round) / 10), total_cost_usd: ($r.total_cost_usd // null),
      model: (($r.modelUsage // {} | to_entries | max_by(.value.costUSD // 0) | .key) // $model)}' >"$LOG"
  : >"$OUT_DIR/changes.patch"
  if [ "$status" = agent-done ]; then
    scrubbed bash -c "git add -A -- . ':(exclude)EVIDENCE.md' && git diff --cached --binary" >"$OUT_DIR/changes.patch"
    # Carried to publish in the run log (the only file besides the patch that reaches it). A regular file only:
    # never follow a symlink the agent made.
    local ev="$WORKDIR/EVIDENCE.md"
    if [ -f "$ev" ] && [ ! -L "$ev" ]; then log_set --rawfile ev <(head -c 65536 "$ev") '.evidence = $ev'; fi
  fi
  echo "agent finished: $status"
}

# Sends one GraphQL request to Linear and prints the response. The key goes in a 0600 header file only.
linear() {
  local dir out
  dir=$(mktemp -d)
  (umask 077; printf 'Authorization: %s\n' "$LINEAR_API_KEY" >"$dir/auth")
  jq -nc --arg q "$1" --argjson v "$2" '{query: $q, variables: $v}' >"$dir/req.json"
  out=$(curl -sS https://api.linear.app/graphql -H @"$dir/auth" -H 'Content-Type: application/json' \
    --data "$(cat "$dir/req.json")") || { rm -rf "$dir"; return 1; }
  rm -rf "$dir"
  printf '%s\n' "$out"
}
issue_vars() { jq -nc --arg id "$(ticket identifier)" "{id: \$id} + $1" "${@:2}"; }

# No PR (failed, timeout, no-changes): keep the ticket's state, label it needs-human so it isn't re-picked.
# The label comes from the issue's own team first, then a workspace label (one with no team), never
# another team's label (FAC-27).
needs_human() {
  local label
  label=$(linear 'query($id: String!) { issue(id: $id) { team { labels(filter: {name: {eq: "needs-human"}}) { nodes { id } } } } }' \
    "$(issue_vars '{}')" | jq -er '.data.issue.team.labels.nodes[0].id') \
    || label=$(linear 'query { issueLabels(filter: {name: {eq: "needs-human"}, team: {null: true}}) { nodes { id } } }' '{}' \
      | jq -er '.data.issueLabels.nodes[0].id') \
    || { echo "Linear: needs-human label not found in the issue's team or the workspace" >&2; return 1; }
  linear 'mutation($id: String!, $labelId: String!) { issueAddLabel(id: $id, labelId: $labelId) { success } }' \
    "$(issue_vars '{labelId: $l}' --arg l "$label")" | jq -e '.data.issueAddLabel.success' >/dev/null \
    || { echo "Linear: adding needs-human failed" >&2; return 1; }
  echo "labelled $(ticket identifier) needs-human"
}

# PR opened: move the ticket to In Review in its own team, so the pick step never picks it again.
in_review() {
  local state
  state=$(linear 'query($id: String!) { issue(id: $id) { team { states(filter: {name: {eq: "In Review"}}) { nodes { id } } } } }' \
    "$(issue_vars '{}')" | jq -er '.data.issue.team.states.nodes[0].id') \
    || { echo "Linear: In Review state not found" >&2; return 1; }
  linear 'mutation($id: String!, $stateId: String!) { issueUpdate(id: $id, input: {stateId: $stateId}) { success } }' \
    "$(issue_vars '{stateId: $s}' --arg s "$state")" | jq -e '.data.issueUpdate.success' >/dev/null \
    || { echo "Linear: moving to In Review failed" >&2; return 1; }
}

# The PR body with the agent's evidence in place of the marker. Agent text goes in a fenced block with
# backticks removed, so it can't close the block or add contract lines; capped at 60 lines, 4000 characters.
pr_body() {
  jq -rn --arg body "$(ticket prBody)" --arg ev "$1" '
    ($ev | gsub("[`\r]"; "") | sub("\\s+$"; "")) as $e
    | if $e == "" then "Agent provided no evidence."
      else ($e | split("\n")) as $lines
        | ($lines[:60] | join("\n")) as $kept
        | "```text\n" + $kept[:4000] + "\n```"
          + (if ($lines | length) > 60 or ($kept | length) > 4000 then "\n(truncated)" else "" end)
      end
    | . as $block
    | if ($body | contains("<!-- agent-evidence -->")) then $body | split("<!-- agent-evidence -->") | join($block)
      else $body + "\n\n- **Evidence:**\n\n" + $block end'
}

publish() {
  [ -f "$LOG" ] || { echo "no run log: the agent job did not finish" >&2; return 1; }
  local evidence
  evidence=$(jq -r '.evidence // ""' "$LOG")
  log_set 'del(.evidence)' # the run log is kept 30 days and ingested; evidence belongs only in the PR
  if [ "$(jq -r .status "$LOG")" != agent-done ]; then
    echo "nothing to publish: $(jq -r .status "$LOG")"; needs_human; return
  fi
  if [ ! -s "$OUT_DIR/changes.patch" ]; then
    log_set '.status = "no-changes"'; echo "agent made no changes"; needs_human; return
  fi
  local tmp clone branch pr
  tmp=$(mktemp -d)
  clone="$tmp/repo"
  branch=$(ticket branch)
  # Token comes from GH_TOKEN via a credential helper, never from a URL or argument.
  g() { git -c core.hooksPath=/dev/null -c credential.helper= \
    -c credential.helper='!f() { echo username=x-access-token; echo "password=$GH_TOKEN"; }; f' "$@"; }
  g clone -q --depth 1 --branch "$BASE_BRANCH" "$REPO_URL" "$clone"
  cd "$clone"
  g checkout -q -b "$branch"
  g apply --index "$OUT_DIR/changes.patch"
  g -c user.name=factory-agent -c user.email=factory-agent@users.noreply.github.com \
    commit -qm "$(ticket identifier): $(ticket title)"
  g push -q origin "$branch"
  pr_body "$evidence" >"$tmp/body.md"
  pr=$(gh pr create --repo "$GITHUB_REPOSITORY" --base "$BASE_BRANCH" --head "$branch" \
    --title "$(ticket identifier): $(ticket title)" --body-file "$tmp/body.md" | tail -1)
  log_set --arg pr "$pr" '.pr = $pr | .status = "pr-opened"'
  echo "opened $pr"

  # Comment first, so the PR link reaches Linear even if the In Review move fails.
  linear 'mutation($id: String!, $body: String!) { commentCreate(input: {issueId: $id, body: $body}) { success } }' \
    "$(issue_vars '{body: $b}' --arg b "[agent] PR: $pr")" | jq -e '.data.commentCreate.success' >/dev/null \
    || { echo "Linear comment failed" >&2; return 1; }
  in_review
}

# Autofix: one commit on the PR's existing branch. The branch must still be at the commit the agent fixed;
# if it moved, the patch is not applied and the run fails loudly.
# The PR also gets needs-human, so a person sees it in GitHub as well as in Linear.
pr_needs_human() {
  gh pr edit "$(ticket pr)" --repo "$GITHUB_REPOSITORY" --add-label needs-human >/dev/null \
    || echo "could not label PR #$(ticket pr) needs-human" >&2
}

push_fix() {
  [ -f "$LOG" ] || { echo "no run log: the fix job did not finish" >&2; pr_needs_human; needs_human; return 1; }
  local evidence
  evidence=$(jq -r '.evidence // ""' "$LOG")
  log_set 'del(.evidence)'
  if [ "$(jq -r .status "$LOG")" != agent-done ]; then
    echo "nothing to push: $(jq -r .status "$LOG")"; pr_needs_human; needs_human; return
  fi
  if [ ! -s "$OUT_DIR/changes.patch" ]; then
    log_set '.status = "no-changes"'; echo "agent made no changes"; pr_needs_human; needs_human; return
  fi
  local tmp clone branch pr round head
  tmp=$(mktemp -d)
  clone="$tmp/repo"
  branch=$(ticket branch)
  pr=$(ticket pr)
  round=$(ticket round)
  g() { git -c core.hooksPath=/dev/null -c credential.helper= \
    -c credential.helper='!f() { echo username=x-access-token; echo "password=$GH_TOKEN"; }; f' "$@"; }
  g clone -q --depth 1 --branch "$branch" "$REPO_URL" "$clone"
  cd "$clone"
  head=$(git rev-parse HEAD)
  if [ "$head" != "$(ticket headSha)" ]; then
    echo "branch $branch moved since the review ($head); not pushing" >&2; return 1
  fi
  g apply --index "$OUT_DIR/changes.patch"
  g -c user.name=factory-agent -c user.email=factory-agent@users.noreply.github.com \
    commit -qm "$(ticket identifier): autofix round $round"
  g push -q origin "$branch"
  log_set --arg pr "https://github.com/$GITHUB_REPOSITORY/pull/$pr" '.pr = $pr | .status = "fix-pushed"'
  echo "pushed autofix round $round to $branch"

  jq -rn --arg ev "$evidence" --arg round "$round" '
    ($ev | gsub("[`\r]"; "") | sub("\\s+$"; "")) as $e
    | "**Autofix round \($round)** pushed for the review'"'"'s must-fix findings.\n\n"
      + (if $e == "" then "Agent provided no evidence." else "```text\n" + ($e | split("\n")[:60] | join("\n"))[:4000] + "\n```" end)' \
    >"$tmp/comment.md"
  gh pr comment "$pr" --repo "$GITHUB_REPOSITORY" --body-file "$tmp/comment.md" >/dev/null \
    || echo "PR comment failed" >&2
  linear 'mutation($id: String!, $body: String!) { commentCreate(input: {issueId: $id, body: $body}) { success } }' \
    "$(issue_vars '{body: $b}' --arg b "[agent] autofix round $round pushed to PR #$pr")" \
    | jq -e '.data.commentCreate.success' >/dev/null || { echo "Linear comment failed" >&2; return 1; }
}

case "$PHASE" in
  agent) run_agent "$(build_prompt)" ;;
  publish) publish ;;
  fix) run_agent "$(fix_prompt)" ;;
  push-fix) push_fix ;;
  needs-human) needs_human ;;
  *) echo "unknown phase: $PHASE" >&2; exit 2 ;;
esac
