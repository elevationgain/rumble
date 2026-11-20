---
name: implement
description: Build one unit of work with an implement → independent review loop, then hand off to a human through a PR. Use when the user runs /rumble:implement, or when the repo has .claude/rumble.md and the user asks for a code change that will end up in a PR (a feature, fix, refactor, tests, or a plan section). Not for questions, docs-only edits, trivial one-liners, or when the user says to skip Rumble.
argument-hint: <plan-file[#section] | description>
---

# /rumble:implement

Runs the loop: the `rumble:implementer` agent writes the code and tests, a
separate `rumble:reviewer` agent reviews it, and the two go back and forth
until the reviewer approves. Then a PR is opened for a human. You
orchestrate. You don't write product code yourself, and you never merge.

Input: `$ARGUMENTS`

Working files go in `$WORK`: this session's scratchpad directory if it has
one, otherwise a `mktemp -d` directory. Never write them into the repo.

The loop has to spawn a fresh implementer and reviewer every round, so it
needs the Agent tool. If you can't spawn agents (for example, you are a
forked agent), stop before step 0 and say so. Don't do the implementer's
or reviewer's work yourself. To run several loops at once, dispatch each
as a `general-purpose` agent, not a fork.

## 0. Load the project config

Read `.claude/rumble.md`. If it doesn't exist, draft one from
`${CLAUDE_PLUGIN_ROOT}/templates/rumble.md`. Fill it in from the project's
`CLAUDE.md`, `AGENTS.md`, test and CI config, package scripts and any
testing doc, then show it to the user. Write it only once they approve, and
tell them to commit it with the work.

Where the config's gate says `<plugin>`, it means this plugin's root,
`${CLAUDE_PLUGIN_ROOT}`. Leave `<plugin>` literal in the config so it
survives plugin upgrades; substitute it when you run the gate, and give
both agents the resolved path every round.

Then read the config's optional `## Settings` section:
`python3 ${CLAUDE_PLUGIN_ROOT}/scripts/depth.py settings > $WORK/settings.json`.
It prints `profile`, `critical_paths`, `sample_rate` and `max_rounds` as
JSON; with no section they are `standard`, `[]`, `0` and `4`, which is the
loop as it ran before depths existed. Exit 1 means an unknown key or a bad
value: show the problems it names and stop. Don't fix the section
yourself; it changes only through a change a human merges.

## 1. Pin down the brief

- **Plan file given:** read it. If no section or phase is named and the plan
  has more than one, ask which one. A brief is one PR-sized unit.
- **Description given:** turn it into a brief of 3–8 bullets: what changes,
  acceptance criteria, which test layers apply. When the request can
  reasonably be read more than one way, the brief lists the readings and
  the one chosen. Show it to the user and get a yes before starting.

Every brief ends with an **Outcomes** line: the IDs from
`.claude/rumble/ledger.md` it adds, changes or relies on, or `none`. For an
outcome it adds, give it an ID now:
`python3 ${CLAUDE_PLUGIN_ROOT}/scripts/ledger.py add --kind <never|does> --origin "brief <YYYY-MM-DD> (\"<request>\")" "<statement>"`.
It lands as `proposed`. Never set `approved` yourself: only the developer
approves, by saying "approve O-NNN" in their own prompt.

Write the brief to `$WORK/brief.md`. Both agents get the same brief, word
for word.

### Triage the depth

Before round 1, pick how much loop the brief gets. Depths, lowest first:
`light`, `standard`, `critical` (see step 3).

1. List the repo-relative paths you expect the work to touch, one per
   line, in `$WORK/paths.txt`.
2. Get the floor:
   `python3 ${CLAUDE_PLUGIN_ROOT}/scripts/depth.py minimum --paths $WORK/paths.txt [--never] > $WORK/minimum.json`.
   Pass `--never` when an outcome in the brief's Outcomes line is
   `kind: never` in `.claude/rumble/ledger.md`. It prints
   `{"minimum": "<depth>", "reasons": [...]}`.
3. Judge the plan's signals and propose a depth: whether the change can
   be undone (migrations, data deletion, auth, anything sent outside the
   repo), its size (files, shared code), whether it's new code or an edit
   to tested code, test coverage over the area, and whether it touches
   `never` outcomes. A brief that asks for a depth sets your proposal to
   at least that.
4. Resolve:
   `python3 ${CLAUDE_PLUGIN_ROOT}/scripts/depth.py resolve --minimum <minimum> --proposed <proposed>`
   prints the higher of the two. That is the run's depth. Neither you
   nor a brief can go below the minimum.
5. Show the depth with a one-line reason next to the brief, e.g.
   "Depth: light (minimum light: profile prototype; small edit to tested
   code)". The user's yes to a described brief covers it. For a plan-file
   brief, ask for a yes only when the depth is `light`, which only a
   `profile: prototype` setting allows.

Keep the depth, the minimum, its `reasons` and your signals (a few words
each) for the run record.

These, step 0 and the triage are the only places the loop asks the user
anything.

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

## 3. Loop (max `max_rounds` rounds)

`max_rounds` comes from `$WORK/settings.json` (4 when the config has no
`## Settings`). The depth decides the shape of each round:

- **`standard`:** implement → commit → review, below.
- **`critical`:** the same as `standard` for now. The critical-only stages
  (a separate test writer, the plan stage and a second opinion) arrive in
  later phases; the run record and the PR say so.
- **`light`:** implement → commit, with no reviewer. Tell the implementer
  the depth is `light`, so its report adds a "Self-check" line. The
  implementer runs the gate itself and you run it again at handoff. Go to
  step 4 when the report's gate run passed and every Self-check item is
  met. Otherwise run another light round, passing the implementer its own
  Self-check and gate failure, until `max_rounds`; then stop with status
  **needs human decision**.

Each round:

1. **Implement.** Spawn `rumble:implementer` (Agent tool). Pass it the brief,
   the round number, the depth when it is `light`, and from round 2 on the
   reviewer's full previous review (or, for `light`, its own Self-check
   and gate failure). Wait for its report.
2. **Commit the round** so the reviewer sees a stable diff. Stage by name
   only the files in the report's "Changed" and "Tests added/changed"
   lines (`git add -- <paths>`), never `git add -A` or `git add .`. In
   round 1, also stage `.claude/rumble/ledger.md` if step 1 added
   entries. Then
   check `git status --porcelain`:
   - A changed or untracked file the report doesn't list: build output
     the gitignore should cover, or something the implementer didn't
     report. Leave it unstaged and mention it in the status line; if it
     looks like part of the work, ask the implementer about it next round.
   - A staged file that looks like a secret (`.env*`, `*.pem`, `*.key`,
     `*.p12`, credentials or token files): unstage it and stop. Tell the
     user.

   Then `git commit -m "<summary> (round N)"`.

   **Re-check the depth.** Write the paths the work actually touched,
   `git diff --name-only $(cat $WORK/start_sha)..HEAD`, to
   `$WORK/paths.txt` and run `depth.py minimum` on it again (with
   `--never` if triage used it). The depth never goes down. If the new
   minimum is higher than the current depth, raise the depth to it for the rest of the run, set
   `depth_raised_mid_run`, and say so in the status line ("round 1: diff
   touches src/auth/, depth raised light → critical"). A light run raised
   this way goes on to the review below in this same round.
3. **Review** (`standard` and `critical` only). Spawn a **fresh**
   `rumble:reviewer` every round, so no reviewer inherits the
   implementer's context. Pass it the brief, the base branch, the start
   commit, the round number, the implementer's
   "Assumptions" line, and, from round 2 on, the previous findings with the
   implementer's "Findings addressed" section. Don't pass the rest of the
   implementer's report. The reviewer reads the
   diff itself.
4. **Decide** from the reviewer's `Verdict:` line and `Unresolved` line:
   - `Unresolved` is non-empty and no other finding is blocking → stop
     looping and go to step 4 with status **needs human decision**,
     whatever the verdict.
   - `APPROVE` → go to step 4 (handoff).
   - `CHANGES_REQUESTED` → next round.
   - The same blocking finding comes back unchanged for a second time, or
     round `max_rounds` ends without approval → stop looping and go to
     step 4 with status **needs human decision**.

Append each round's implementer report and review to `$WORK/log.md`.

Give the user a one-line status at each step change, e.g. "round 2: reviewer
requested 3 changes (2 blocking)".

## 4. Hand off to a human

1. Run the config's gate yourself, plus each extra layer the diff touches
   whose prerequisites are available. If anything fails after an APPROVE,
   run one more round at the run's depth (implementer → reviewer, or
   implementer only for `light`). Never hand off red. Before
   that round, mark each brief outcome whose test failed:
   `python3 ${CLAUDE_PLUGIN_ROOT}/scripts/ledger.py regress O-NNN`, and
   in that round's step 2 also stage `.claude/rumble/ledger.md` yourself.

   **Sampled review (light only).** If the run is still `light` when the
   gate passes, run
   `python3 ${CLAUDE_PLUGIN_ROOT}/scripts/depth.py sample --rate <sample_rate> --seed <run_id>`.
   On `yes`, spawn a fresh `rumble:reviewer` with the same inputs as a
   round's review. Never tell the implementer the run was sampled. The
   review doesn't block and starts no new round: whatever its verdict, go
   on to handoff. Each of its blocking findings is a light-run miss;
   count them for the run record and list them in the PR body. Append the
   review to `$WORK/log.md`.
2. Check the diff contains only this work: `git log --oneline <base>..HEAD`.
3. **Update the Ledger.** Take `handoff_sha=$(git rev-parse HEAD)` first.
   Run `python3 ${CLAUDE_PLUGIN_ROOT}/scripts/ledger.py validate`. For
   each brief outcome whose test (the one its `proof:` line names) passed
   in the step-1 gate run, write the gate command, the output lines that
   name the outcome's ID and the final summary line to `$WORK/O-NNN.txt`,
   then
   `python3 ${CLAUDE_PLUGIN_ROOT}/scripts/ledger.py verify O-NNN --sha $handoff_sha --output $WORK/O-NNN.txt`.
   That copies the output to `.claude/rumble/evidence/O-NNN.txt` and marks
   the entry `verified` at the handoff sha. It skips a `proposed` entry,
   which stays proposed until the developer approves it; say so in the PR.
4. **Record the run** (see "Run record" below). Write the record and
   commit only it and the Ledger changes from step 3:
   `git add .claude/rumble/runs/<run_id>.json .claude/rumble/ledger.md .claude/rumble/evidence &&
   git commit -m "rumble: record run <run_id>"` (add the Ledger paths only
   if they exist).
5. `git push -u origin HEAD`, then open the PR with `gh pr create`. Title:
   what the change does. Body:
   - **Summary**: 2–4 bullets from the brief
   - **Rumble result**: approved in round N (for `light`, self-checked in
     round N), or needs a human decision on finding(s) X
   - **Depth**: the depth and the minimum with its reasons, e.g. "Depth:
     standard (minimum standard: profile standard; raised mid-run from
     light)". Add "sampled: N light-run misses" with each miss listed when
     the sampled review ran, and for `critical`, that the critical-only
     stages (test writer, plan stage, second opinion) arrive in later
     phases
   - **Outcomes**: each brief outcome with its status after step 3, and
     any still `proposed` (the developer approves with "approve O-NNN")
   - **Testing strategy**: the reviewer's final checklist, verbatim
     (for an unsampled `light` run, the implementer's Self-check instead)
   - **Checks**: what ran locally and the result; anything not run, and why
   - **For the human reviewer**: nits the loop left, unresolved findings,
     and the implementer's "Open concerns" and "Assumptions" lines
   - the round log from `$WORK/log.md` in a collapsed `<details>` block
   - this line, verbatim apart from the values, which `/rumble:retro`
     parses: `Rumble run: <run_id> · handoff <handoff_sha>`
   - any attribution footer the session requires
6. Stop. Give the user the PR URL and one line on what needs their eyes.
   The loop never merges. After the PR merges, `/rumble:retro <PR#>`
   captures what the human changed.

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
  "outcomes": { "added": 1, "verified": 2, "regressed": 0 },
  "depth": "light | standard | critical",
  "depth_minimum": "light | standard | critical",
  "depth_reasons": ["profile standard sets the floor at standard", "signal: small edit to tested code"],
  "depth_raised_mid_run": false,
  "sampled": false,
  "light_run_misses": 0,
  "handoff_sha": "<full sha>"
}
```

Counts come from `$WORK/log.md` and cover every round: each finding id
counts once, at its severity when first raised. `test_integrity_violations`
counts findings from the reviewer's "Test integrity" check (an undeclared
test-file change, or a new test missing red-before-green evidence) across
all rounds, whether or not they were later withdrawn — this number should
be zero far more often than it isn't; a nonzero value across many runs is
a signal the implementer's instructions on this need sharpening.
`outcomes` counts Ledger entries: `added` is entries the run created
(IDs in `.claude/rumble/ledger.md` at handoff but not at the start
commit), `verified` and `regressed` are entries step 3 and step 1 left in
that status. `depth` is the depth the run ended at. `depth_minimum` is
the highest minimum `depth.py minimum` printed during the run, and
`depth_reasons` is that run's `reasons` plus your triage signals, each
prefixed `signal: `. `depth_raised_mid_run` is true when a round's
re-check raised the depth. `sampled` is true when the sampled review
ran, and `light_run_misses` counts its blocking findings (0 otherwise).
A `critical` run adds `"note: critical-only stages (test writer, plan
stage, second opinion) arrive in later phases"` to `depth_reasons`. For
a run that ended `light`, `result` is `approved` when the Self-check and
gate passed, `round1_verdict` is `null`, and `findings`, `disputed`,
`withdrawn` and `unresolved` are 0: the sampled review's findings count
only in `light_run_misses`. `plugin_version` and `config_sha` tie the
run to the guidance it ran under, so a change in quality can be traced to a change in the prompts or
the config. A run that stops before handoff writes no record.
