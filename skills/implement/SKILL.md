---
name: implement
description: Build one unit of work with an implement → independent review loop, then hand off to a human through a PR. Use when the user runs /rumble:implement, or when the repo has .claude/rumble.md and the user asks for a code change that will end up in a PR (a feature, fix, refactor, tests, or a plan section). Not for questions, docs-only edits, trivial one-liners, or when the user says to skip Rumble.
argument-hint: <plan-file[#section] | description>
---

# /rumble:implement

Runs the loop: the `rumble:implementer` agent writes the code and tests, a
separate `rumble:reviewer` agent reviews it, and the two go back and forth
until the reviewer approves. Then a PR is opened for a human. In split
mode (`Tests: split` in the brief) a separate `rumble:test-writer` agent
writes the tests first, and the implementer writes the code that makes
them pass. You orchestrate. You don't write product code yourself, and you
never merge.

Input: `$ARGUMENTS`

Working files go in `$WORK`: this session's scratchpad directory if it has
one, otherwise a `mktemp -d` directory. Never write them into the repo.

The loop has to spawn fresh agents every round, so it needs the Agent
tool. If you can't spawn agents (for example, you are a forked agent),
stop before step 0 and say so. Don't do the test writer's, implementer's
or reviewer's work yourself. To run several loops at once, dispatch each
as a `general-purpose` agent, not a fork.

## 0. Load the project config

Read `.claude/rumble.md`. If it doesn't exist, draft one from
`${CLAUDE_PLUGIN_ROOT}/templates/rumble.md`. Fill it in from the project's
`CLAUDE.md`, `AGENTS.md`, test and CI config, package scripts and any
testing doc, then show it to the user. Write it only once they approve, and
tell them to commit it with the work.

## 1. Pin down the brief

- **Plan file given:** read it. If no section or phase is named and the plan
  has more than one, ask which one. A brief is one PR-sized unit.
- **Description given:** turn it into a brief of 3–8 bullets: what changes,
  acceptance criteria, which test layers apply. When the request can
  reasonably be read more than one way, the brief lists the readings and
  the one chosen. Show it to the user and get a yes before starting.

Then decide the test mode and record it in the brief as its own line,
`Tests: split` or `Tests: inline`, with a few words on why, so the user
sees it when approving (for a plan file, add it to the brief and give it
in the step's status line):

- `split` when the brief adds or changes behavior.
- `inline` when the change is prompt-, doc- or config-only, or the config's
  testing strategy requires no tests for it. The loop then runs as one
  implementer and one reviewer per round, with no test writer.

The user can override it when approving.

These, and step 0, are the only places the loop asks the user anything.
Write the brief to `$WORK/brief.md`. Every agent gets the same brief, word
for word.

## 2. Branch

Follow the config's "Branching and PRs" section. Absent other rules:
`git fetch origin`, then confirm the base branch is in sync with its
remote (`git rev-list --left-right --count origin/<base>...<base>` prints
`0 0`). If it isn't, stop and tell the user. Then branch off it as
`<type>/<short-description>`. If you're already on a non-base branch for
this work, stay on it.

Then save `git rev-parse HEAD` to `$WORK/start_sha`. Test files that exist
at the start commit are frozen for this run. On a branch that already has
commits, that includes tests an earlier run added, not only the ones on
the base branch.

## 3. Loop (max 4 rounds)

Each round:

0. **Write tests (split mode only).** First save `git rev-parse HEAD` to
   `$WORK/round_base_<N>`: the commit this round starts from. Then spawn
   `rumble:test-writer`: round 1 always; from round 2 on only when the
   previous review has findings tagged `[test-writer]` (otherwise go to
   loop step 1). Pass it the brief, the round number, the start commit,
   and from round 2 on only the `[test-writer]` findings, verbatim.
   Never pass it the implementer's report or any of the diff. Before
   spawning it, save `git status --porcelain --untracked-files=all` to
   `$WORK/pre_tests_status`, and copy each file it lists that exists
   into `$WORK/pre_tests/` at the same relative path. Wait for its
   report, then stage by name only the files in its "Files" line that
   sit where the config's "Test layout" puts tests and are not in
   `$WORK/pre_tests_status`. Any other file it changed must not reach
   the implementer. That is a file in `git status --porcelain
   --untracked-files=all` now but not in `$WORK/pre_tests_status`, or a
   file in `$WORK/pre_tests_status` that its "Files" line names, that no
   longer matches its copy in `$WORK/pre_tests/` (`cmp`), or that exists
   now without one, listed or not. Revert it: a pre-dirty file by copying
   its `$WORK/pre_tests/` copy back (with no copy, move it into
   `$WORK/strays/`), any other tracked file with `git restore -- <path>`, an
   untracked one by moving it into `$WORK/strays/`. Name each one in the
   status line and to the reviewer in loop step 3.
   If anything is staged, commit with `git commit -m "tests (round N)"`
   and save that commit's sha as `$WORK/tests_sha_<N>`. If nothing is
   (it disputed every finding, or changed only files outside the layout),
   make no commit and write no `tests_sha_<N>`; the round goes on, and
   the reviewer diffs from `$WORK/round_base_<N>`. Append the staged
   paths to `$WORK/test_files`, one per line, no duplicates: these are
   the test-writer files, frozen for the implementer for the rest of the
   run. Wherever a step below passes the contents of `$WORK/test_files`
   and the file is empty or absent, pass `none`.
1. **Implement.** Spawn `rumble:implementer` (Agent tool). Pass it the brief,
   the round number, and from round 2 on the reviewer's full previous
   review. In split mode also pass the contents of `$WORK/test_files`.
   Wait for its report.
2. **Commit the round** so the reviewer sees a stable diff. Stage by name
   only the files in the report's "Changed" and "Tests added/changed"
   lines (`git add -- <paths>`), never `git add -A` or `git add .`. Then
   check `git status --porcelain`:
   - A changed or untracked file the report doesn't list: build output
     the gitignore should cover, or something the implementer didn't
     report. Leave it unstaged and mention it in the status line; if it
     looks like part of the work, ask the implementer about it next round.
   - A staged file that looks like a secret (`.env*`, `*.pem`, `*.key`,
     `*.p12`, credentials or token files): unstage it and stop. Tell the
     user.

   Then `git commit -m "<summary> (round N)"`.
3. **Review.** Spawn a **fresh** `rumble:reviewer` every round, so no
   reviewer inherits the implementer's context. Pass it the brief, the base
   branch, the start commit, the round number, the implementer's
   "Assumptions" line, and, from round 2 on, the previous findings with the
   implementer's "Findings addressed" section. In split mode also pass
   the contents of `$WORK/test_files`, `$WORK/round_base_<N>`, this
   round's `$WORK/tests_sha_<N>` (if one was written), the test writer's
   full report (if one ran this round, committed or not), any files
   reverted from it in loop step 0, and the implementer's "Test disputes"
   line. From round 2 on also pass, from `$WORK/log.md`, the "Not
   covered" line of every earlier test-writer report this run, and every
   earlier round's implementer "Test disputes" line with that round's
   review "Test disputes" line. Don't pass the rest of the
   implementer's report. The reviewer reads the
   diff itself.
4. **Decide** from the reviewer's `Verdict:` line:
   - `APPROVE` → go to step 4 (handoff).
   - `CHANGES_REQUESTED` → next round. In split mode, findings tagged
     `[test-writer]` go to the next round's test writer and the rest to
     the implementer.
   - The same blocking finding comes back unchanged for a second time, or
     round 4 ends without approval → stop looping and go to step 4 with
     status **needs human decision**.

At the end of each round, append its test-writer report (split mode),
implementer report and review to `$WORK/log.md`.

Give the user a one-line status at each step change, e.g. "round 2: reviewer
requested 3 changes (2 blocking)".

## 4. Hand off to a human

1. Run the config's gate yourself, plus each extra layer the diff touches
   whose prerequisites are available. If anything fails after an APPROVE,
   run one more implementer → reviewer round. Never hand off red.
2. Check the diff contains only this work: `git log --oneline <base>..HEAD`.
3. **Record the run** (see "Run record" below). Take
   `handoff_sha=$(git rev-parse HEAD)` first, then write the record and
   commit only that file: `git add .claude/rumble/runs/<run_id>.json &&
   git commit -m "rumble: record run <run_id>"`.
4. `git push -u origin HEAD`, then open the PR with `gh pr create`. Title:
   what the change does. Body:
   - **Summary**: 2–4 bullets from the brief
   - **Rumble result**: approved in round N, or needs a human decision on
     finding(s) X
   - **Testing strategy**: the reviewer's final checklist, verbatim
   - **Checks**: what ran locally and the result; anything not run, and why
   - **For the human reviewer**: nits the loop left, unresolved findings,
     and the implementer's "Open concerns" and "Assumptions" lines (in
     split mode, the test writer's too)
   - the round log from `$WORK/log.md` in a collapsed `<details>` block
   - this line, verbatim apart from the values, which `/rumble:retro`
     parses: `Rumble run: <run_id> · handoff <handoff_sha>`
   - any attribution footer the session requires
5. Stop. Give the user the PR URL and one line on what needs their eyes.
   The loop never merges. After the PR merges, `/rumble:retro <PR#>`
   (or the project's `rumble-retro` workflow) captures what the human
   changed.

## Run record

One JSON file per run at `.claude/rumble/runs/<run_id>.json`, committed
with the work. One file per run, not a shared log, so parallel PRs never
conflict. `<run_id>` is `<YYYY-MM-DD>-<branch name with / replaced by ->`.

```json
{
  "run_id": "2026-09-24-feat-reject-bad-ratings",
  "date": "2026-09-24",
  "brief": "<one line>",
  "branch": "feat/reject-bad-ratings",
  "base": "main",
  "start_sha": "<full sha from $WORK/start_sha>",
  "plugin_version": "<version from ${CLAUDE_PLUGIN_ROOT}/.claude-plugin/plugin.json>",
  "config_sha": "<git hash-object .claude/rumble.md, first 7 chars>",
  "result": "approved | needs-human",
  "rounds": 2,
  "round1_verdict": "APPROVE | CHANGES_REQUESTED",
  "findings": { "blocking": 3, "nit": 2 },
  "disputed": 1,
  "withdrawn": 1,
  "unresolved": 0,
  "test_integrity_violations": 0,
  "tests": "split | inline",
  "test_disputes": 0,
  "handoff_sha": "<full sha>"
}
```

Counts come from `$WORK/log.md` and cover every round: each finding id
counts once, at its severity when first raised. `test_integrity_violations`
counts findings from the reviewer's "Test integrity" check (an undeclared
test-file change, a new test missing red-before-green evidence, or, in
split mode, an implementer edit to a test-writer file) across
all rounds, whether or not they were later withdrawn — this number should
be zero far more often than it isn't; a nonzero value across many runs is
a signal the implementer's instructions on this need sharpening.
`tests` is the brief's `Tests:` mode. `test_disputes` counts the
test-writer tests the implementer disputed across all rounds, each test
once, whatever the ruling; it is always 0 for `inline`.
`plugin_version` and `config_sha` tie the run to the guidance it ran
under, so a change in quality can be traced to a change in the prompts or
the config. A run that stops before handoff writes no record.
