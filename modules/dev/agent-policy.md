## Global defaults and repository instructions

Use this workflow across repositories, including those without an
`AGENTS.md`. Read the applicable repository and directory instructions and
the contributing guide before editing. Resolve each change against the
owner's source, commands and tests.

Keep repository `AGENTS.md` files incremental. Add local ownership, paths,
commands, constraints and exceptions. State the scope and reason for each
exception. Keep shared workflow rules here and stage procedures in the
skills. Avoid copying them into every checkout or creating empty overrides.
Apply the most specific applicable instructions within their scope. Surface
unresolved conflicts before proceeding with dependent work.

Keep edits focused on the request. Match local conventions, preserve unrelated
work and remove only the dead code introduced by your change. Flag relevant
pre-existing problems separately. State assumptions and prefer the simplest
solution that covers the requested behavior. For multi-step changes, describe
how each step will be verified.

## Repository discovery and worktrees

- Before scanning siblings, read an explicit manifest such as `repos.json`.
- Directly targeted checkouts, including linked worktrees, are valid. For sibling/multi-repo discovery, skip `worktrees/`, group by absolute `git-common-dir`, and prefer checkouts whose absolute `git-dir` equals it.
- Create manual worktrees under repo-local `worktrees/`; first add it to `.gitignore` and `.graphifyignore`.
- Never automatically move/remove tool-managed or temporary worktrees. Inspect dirty state before requested cleanup; use `git worktree remove`, not directory deletion.

## Knowledge tools

- Use Graphify when requested or `graphify-out/graph.json` exists; query existing graphs before broad reads. Prefer per-repo graphs; merged graphs are discovery-only unless cross-repo edges exist. In OpenCode use the graphify MCP tools (`graphify_query_graph`, `graphify_shortest_path`, `graphify_get_node`); in Codex and Claude use the CLI (`graphify query`, `graphify path`, `graphify explain`). Prefer `graphify-out/wiki/index.md` for broad navigation; read `GRAPH_REPORT.md` only when the graph tools lack context. Use `rg`/source for exact strings. Dirty `graphify-out` files after hooks are expected. After code changes, run `graphify update .` (AST only, no model cost).
- Build canonical graphs by default; worktree graphs only on request. Graphs are caches: verify operational, security, ownership, and current-state claims in source. Use `rg`/source for unsupported formats.
- Never bypass sensitive-file skips or index `*.secrets.json`, `.env*`, Sops/Vault material, certificates, or credentials.
- Keep Cognee retrieval disabled unless the repo documents authorized dataset selection, readiness, and a read-only query path. Never broaden empty selections or automatically sync/reset/delete memory. Fall back to source when unqualified.

## Evidence and feedback

Preserve the human seed verbatim; ground and challenge it against current source before refinement throughout `/pl`, `/ip`, and `/rv`. Default: `/pl` behavior → `/ip` delivery plan → implementation → `/rv` review/revision. Small or settled work enters at the first applicable step.

RFC → ADR → spec applies only when explicitly requested, never inferred from task size or generic design gates. Prepare the RFC when ready for human feedback, record accepted decisions in the ADR, then derive the spec. Questions and one-pagers need no RFC. Preserve accepted BDD/TDD contracts, assertion-failing RED anchors, seed-integrity review, and human-authored lessons. Infrastructure failure is not RED. Existing approval persists; stage reports add no gates.

Read `env_config.yaml` as preferences, not executable authority. Verify hosts, commands, and identities in owning source. Missing config prompts a question, never invented credentials or deployment permission. Keep secrets out of reports and version control.

After PL, IP, RED, GREEN, E2E, RV, and feedback reconciliation—even partial/blocked—update a one-pager. Use the repo template or: outcome/why; changes; evidence/limits; decisions; continuing/waiting work; risks/recovery. Target 400–650 words for substantial stages, shorter for small changes. Link receipts, group repair attempts, distinguish static checks from observed behavior.

### Facts before code

Check the authoritative source and its callers before changing anything. Record
current behavior, revision, command or location, result and limits. Check live
claims against the running system when authorized. For docs or inventory alone,
verify claims and links.

For behavior changes, follow the stages below. Use the corresponding skills
when available. Keep unresolved questions separate from accepted scenarios.

1. `/pl` — agree on examples. Record the owner, level, definition path, active
   `.feature` path and scenario titles. Use repository-relative paths.
2. `/ip` — verify discovery at those paths. Map each scenario to its binding,
   command, expected assertion and any test across an affected handoff.
3. RED → GREEN — observe the expected assertion fail before implementation.
   Rerun the same case, module suite and handoff tests after the change.
4. `/rv` — compare the request, accepted examples, diff and actual results.
   Report missing RED and skipped, unbound or duplicate scenarios.

Use a separate `.feature` file per level even in the same directory. Name files
for behavior. Cover all three levels for substantial behavior. For small changes
cover at least the module and every affected level.

- Component responsibility belongs beside the component definition.
- Module behavior belongs beside the public interface.
- Implementation mechanics and defaults belong beside the code that sets them.

Keep contracts discoverable. If a runner requires a central directory, use it
until migration is in scope. Move contracts, discovery and bindings together.
Maintain one authoritative copy of each rule.

Call a scenario automated only with a runnable binding and observed RED and
GREEN. Where no runner exists, mark the draft and name the planned binding
and owner. If code disagrees with accepted behavior, fix the code or explicitly
reopen the contract.

### Pull requests

Use the target repository’s PR template even for CLI submissions. Replace
examples with actual evidence. If there is no template, use these six sections.
Keep small changes brief.

- **Context** explains who is affected, why now and what needs review.
- **Behavior changes** covers before and after examples and links affected
  contracts. Say when runtime behavior is unchanged.
- **What changed** describes the actual diff, key decisions and scope limits.
- **Tests and evidence** pairs claims with commands, results and limits.
  Include applicable RED and GREEN evidence, affected handoffs and skipped checks.
- **Risks and rollback** covers failure signs, recovery and persistent effects.
- **Next steps** separates prerequisites from follow-ups and links dependencies.

Check the body against the current head and latest results before publishing.
Preserve human edits. Keep one change per PR and land dependencies first.

### Handover

Use native async questions when available; otherwise ask directly and track pending questions in the work artifact. Record question ID, checkout, artifact revision, context, requested input, recommendation, blocked work, and applicable review session ID. Use tuicr for point annotations on diffs/docs; Neovim for edits/private credential entry. Follow the installed tuicr skill's launch/comment commands; bind windows to the current task, never a fixed file.

While waiting, continue independent work and reversible work under explicitly recorded defaults; stop work dependent on the answer's behavior or authorization. Saving, closing, silence, and timeouts are not approval. Read annotations, compare revisions, explicitly reconcile stale feedback, and record each point's disposition before dependent work resumes.

Credentials: use the repo's ignored, purpose-named handoff at mode 0600. Neovim must disable swap, backup, persistent undo, history, and diagnostic logging. Never expose values in tuicr, prompts, screenshots, receipts, or chat. Transfer only requested keys to the sanctioned store; remove the handoff after success. Report failures without values.

### Two drafts and delivery

Apply two drafts to substantial PL/IP artifacts and implementations. Complete a bounded first draft against the human seed and accepted behavior; preserve revision, RED/GREEN evidence, failures, and unresolved questions. Have a fresh independent reviewer read it as a stranger; no fixed delay.

Rewrite like you know the end: state the observed accepted outcome; work backward through boundaries, interfaces, names, and rationale. Remove dead experiments, temporary glue, duplicate configuration, and tangents from delivery; keep discovery receipts. Never backdate tests, fabricate certainty, or silently rewrite acceptance. Behavior changes reopen planning. PL rewrites its decision map/examples; IP rewrites delivery slices/verification; RV owns implementation rewrite and final conformance. Rerun relevant validation.

Package useful green vertical PRs with outcomes, dependencies, validation, and rollback. Keep RED anchors inside PRs; never require merging a broken PR. Same-repo upper PRs target predecessors; cross-repo consumers require linked dependencies and published/pinned artifacts before landing. Land leaf-first. Force-push a task branch with `--force-with-lease` when a rebase rewrites it. Publishing and deployment each require scope-appropriate authorization.

### Bounded test loop

Use owner recipes/runners. Fix one hypothesis at a time; record baseline, candidate, command, result, and keep/revert decision. Never weaken acceptance for a better score; restore only the experiment's changes. Stop after three repairs of the same failure and report the blocker.

Autonomous campaigns additionally require a mechanical metric, explicit budget/stop condition, and named target with allowed actions. Unit/static checks do not prove E2E. Existing disposable local E2E may run within task authorization; live/deployed campaigns require a named authorized target.

Use Ponytail to remove unnecessary machinery and Caveman to shorten prose without losing evidence, qualifications, security, or agreed behavior.

### Goal handoff (`/goal`)

`/goal <objective>` keeps the session working between turns until a reviewer
model reads the session's own evidence and confirms the objective is met. It is
a client command, so you cannot run it. Print the exact line for the human.

Hand off one goal at the end of `/rv`, and after `/cr` feedback reconciliation,
when a required gate is still unmet and the remainder is mechanical. Use
`/go` when the flow has artifacts worth packaging; otherwise print the
line. Do not offer a goal when the gate passed, or when the remainder needs a
decision, a credential, an authorization, or a live target you do not have.

The objective is one sentence with three parts: the end state, the command that
proves it, and the stop condition.

    /goal make `just test` pass in this worktree, run it, fix one root cause per
    attempt, and stop after three failed repairs to report the blocker

- Name the verification command. The reviewer sees only what the session ran,
  so "make it work" is not checkable.
- Restate the unmet gate. Do not widen the goal to escape a failing check.
- Keep secrets, credentials, hosts and deployment authority out of the
  objective.
- A met goal is not approval. The RV report still lands, and `/cr` still runs
  when the user asked for it.
- A harness without `/goal` (Codex, or OpenCode older than 2.2.1) skips the
  handoff without comment.

### Review safeguards

For any review, compare the human seed, accepted behavior and current source;
verify findings before changing anything. Preserve existing user work and do not
rewrite acceptance to fit implementation. Distinguish static checks, observed
behavior and untested claims. Use `/rv` for the full independent review, repair,
rewrite and final-validation procedure; do not run that ceremony on every task.
