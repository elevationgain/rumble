# Rumble

A Claude Code plugin for an implement → review loop. One agent builds, a
fresh agent reviews against the project's testing strategy, they go back
and forth until the reviewer approves, then a PR goes to a human.

```
brief ─▶ triage: depth = max(depth.py minimum, proposed)
              │
              ▼
         implementer ─▶ commit ─▶ re-check minimum on the diff (may raise depth)
              ▲                        │ light                 │ standard / critical
              │                        ▼                       ▼
              │                 self-check in the       reviewer (fresh each round)
              │                 implementer's report           │
              └── not met / CHANGES_REQUESTED ─────────────────┤
                                                               ▼ met / APPROVE
                full gate ─▶ (light, if sampled: fresh reviewer, non-blocking)
                                       │
                                       ▼
                                 PR ─▶ human ─▶ merge
                                                        │
                    human runs /rumble:retro <PR#> ◀────┘
                                 │
                         retro_evidence.py
                                 │ exit 0         │ exit 10
                                 ▼                ▼
                  human grades each miss       nothing
                                 │
               grading comment + rumble-retro label on the merged PR
                                 │ rules proposed?
                                 ▼
          chore/rumble-retro-<N> PR ─▶ human merges ─▶ .claude/rumble.md
```

- **Depth per run.** Before round 1 the orchestrator triages the brief
  to `light`, `standard` or `critical`. `scripts/depth.py` computes a
  floor from the config's `## Settings` (the profile, `critical_paths`
  prefixes, and `never` outcomes the brief relies on); the model can
  raise the depth above it, never lower it, and each round re-checks the
  floor against the actual diff. `light` skips the reviewer: the
  implementer self-checks each acceptance criterion and outcome, and a
  `sample_rate` share of light runs get an unannounced, non-blocking
  review whose blocking findings are logged as light-run misses.
  `critical` runs as `standard` for now. With no `## Settings`, every run
  is `standard`.
- **Up to `max_rounds` rounds (4 by default).** The implementer can
  dispute a finding and the reviewer decides it. A finding still in
  dispute after the implementer has disputed it twice goes to the human
  as unresolved rather than looping. So does a finding no change on the
  branch can fix (a conflict with another open PR, a product question
  the brief doesn't answer), in the round it's found.
- **The reviewer is read-only and independent.** It gets the brief and the
  diff, not the implementer's reasoning, and runs the checks itself.
- **Tests are load-bearing, not decoration.** New tests need red-before-green
  evidence; an existing test can't be edited without a declared reason. The
  reviewer treats an undeclared test change or a test with no red evidence
  as blocking.
- **The loop never merges.**

Rumble is pre-1.0 (see `.claude-plugin/plugin.json` for the version):
expect the config format and run records to change between releases.

## Requirements

- Claude Code
- `git`, and a GitHub remote: the loop hands off through a PR and the
  retro reads the merged PR
- `gh`, signed in (`gh auth status`) with push access to the repo
- `python3` (standard library only)
- `jq`, only for aggregating run records

## Install

```
/plugin marketplace add elevationgain/rumble
/plugin install rumble@rumble
```

Claude Code runs a cached copy of the plugin, so a new release reaches
you only when the version in `plugin.json` changes and you update it
through `/plugin`.

To work on Rumble itself, point the marketplace at a local clone
(`/plugin marketplace add /path/to/rumble`), or run
`claude --plugin-dir /path/to/rumble`. Run the tests with
`python3 -m unittest discover -s tests`.

## Getting started in a repo

Rumble does nothing in a repo until it has a `.claude/rumble.md`. Run
`/rumble:implement <your first change>` once: with no config, the first
run drafts one from the repo's `CLAUDE.md`, CI and scripts and asks you
to approve it before it starts. It goes in with that first change; once
it's in the repo, the SessionStart hook routes code changes through the
loop. See
[Per-project config](#per-project-config) for what goes in it.

## Use

In a repo with `.claude/rumble.md`, just ask for the change: "build phase 1
of docs/roles-plan.md", "reject non-integer ratings with a 400". A
SessionStart hook sees the config and tells Claude to send code changes
through the loop. Questions, docs-only edits and trivial one-liners are
left alone, and "no rumble" or "just do it" opts a request out.

Repos without the config are untouched. The hook prints nothing there.

To start it explicitly:

```
/rumble:implement docs/roles-plan.md#phase-1
```

## The Ledger

Each repo keeps the outcomes it promises in `.claude/rumble/ledger.md`:
plain statements of what the software does and must never do, each with
the test that proves it and evidence from the run that verified it.

```
### O-012 · A removed member loses access within 30 s
kind: never
status: verified
proof: tests/integration/gate.test.mjs › "O-012: removed member is locked out"
evidence: .claude/rumble/evidence/O-012.txt (gate output) · verified at a1b2c3d, 2026-11-19
origin: session 2026-11-19 ("deleting a members row should cut access")
```

- **Capture.** In a repo with `.claude/rumble.md`, a Stop hook reads what
  you typed in the turn that just ended. Each sentence with "it should…",
  "should never…", "never…", "make sure…" or "must…/must not…" becomes a
  `proposed` entry, with your sentence and the date as its origin. It's
  plain pattern matching, no model call, and each turn is read once.
  Questions and fenced code are skipped. A statement that matches an
  existing entry (ignoring case, punctuation and whitespace) is merged
  into it instead of added. Because it's pattern matching, a passing
  "never" or "must" in conversation also lands in `proposed`: that's
  what approval is for, and unapproved entries do nothing.
- **By hand.** `/rumble:outcome <statement>` adds one as `proposed`.
- **Approval.** Type "approve O-012", or "approve O-3, O-7 and O-12", in
  any prompt. A UserPromptSubmit hook moves those entries from `proposed`
  to `approved` and leaves any other status alone. A question ("should I
  approve O-3?") or a negation ("don't approve O-12") approves nothing.
  Only text you typed reaches that hook, so the model can't approve, and the agents never set
  `approved`.
- **Runs use it.** A brief lists the outcomes it adds, changes or relies
  on. The implementer names the outcome ID in each test it writes for one
  and points the entry's `proof:` at it. The reviewer checks the diff
  against those outcomes, and blocks any change that moves an entry to
  `approved` or marks one `verified` without proof and evidence. At
  handoff the orchestrator saves the gate output for each outcome whose
  test passed to `.claude/rumble/evidence/O-NNN.txt` and marks it
  `verified` at the handoff sha; an outcome whose test fails goes to
  `regressed`.
- **Validation.** `python3 <plugin>/scripts/ledger.py validate` fails on
  a malformed entry, a duplicate ID, or a `verified` entry without proof
  and evidence. The template puts it in the gate.

## Build packages

A build package is a spec cut into slices, each one PR-sized piece of
behavior with its outcomes, its dependencies and the shared components
it uses. It's a directory with a `build-package.json` that any spec tool,
or a person, can write. The fields and rules are in
[`docs/package-contract.md`](docs/package-contract.md), and
`tests/fixtures/members/` is a complete example.

Check one before building from it:

```
python3 <plugin>/scripts/spec_package.py check <dir>
```

It lists every problem in one run, such as a reference to nothing, a
dependency cycle, or a slice that uses a component without depending on
the one that builds it. If there are no errors, it lists the slices in
build order, each `ready` or `blocked`. A slice waiting on an open
question is blocked, and the rest can still go ahead. `--slice ID` also
fails when that slice is blocked, and `--json` gives the result to a
script. The checker is one standalone file that calls no model and no
network, so a spec tool can run its own copy without installing Rumble.

`/rumble:implement` doesn't read packages yet.

## Learning from misses

Each run commits a record to `.claude/rumble/runs/<run_id>.json`: rounds,
findings, the verdict, outcomes added, verified and regressed, the
depth with its minimum and reasons, whether it was raised mid-run or
sampled and the light-run misses, and the plugin version and config hash
it ran under. The PR body carries a `Rumble run: <id> · handoff <sha>` line.

After the PR merges, the retro reads what the human changed after
handoff and what they commented, sorts each correction (Wrong / Gap /
Override, and why the reviewer let it through), and grades it. Its
results live on GitHub, not in your repo:

- a comment on the merged PR with the grading table, and a
  `rumble-retro` label (later retros search these for repeat misses)
- if a miss no rule covered, a PR from `chore/rumble-retro-<N>` that
  changes only `.claude/rumble.md`, each rule tagged
  `<!-- from #<N> -->`, with the evidence in its body. Merging it
  approves the rules; closing it rejects them.

The agents only ever see rules a human merged.

Run it with `/rumble:retro <PR#>` after the merge. You grade each miss
before anything is posted.

`scripts/retro_evidence.py` decides first. Only commits after handoff
and comments from the repo's owners, members and collaborators count;
bots and anyone else are ignored, so a stranger's comment on a public
repo can't steer the grading. A PR with no `Rumble run:` line, or one
that merged as handed off with no such comments, stops there: nothing
to grade, nothing posted.

A miss from a run whose record says `depth: light` also gets a drafted
triage rule, a `critical_paths` prefix or a `profile` change in
`## Settings`, through the same rules PR.

Aggregate runs with `jq -s . .claude/rumble/runs/*.json`. Round-1
approval rate and misses per retro are the numbers to watch.

## Per-project config

Each project keeps a `.claude/rumble.md` with its base branch, gate
commands, slower test layers, testing-strategy rules, test layout, review
focus and "never" list. See `templates/rumble.md`. If a project has none,
the first run drafts one from its `CLAUDE.md`, CI and scripts for you to
approve.

An optional `## Settings` section sets the depth triage:

```
## Settings

profile: standard          # prototype | standard | critical: the default depth and the floor
critical_paths:            # path prefixes that force `critical`
  - src/auth/
sample_rate: 0.2           # 0-1: share of light runs that also get an unannounced review
max_rounds: 4              # positive integer
```

`prototype` sets the floor at `light`. A path is under a prefix when it
equals it or sits below it as a directory, so `src/auth/` doesn't match
`src/authz/`. No section means `standard`, no critical paths,
`sample_rate: 0` and `max_rounds: 4`, the loop as it was before depths.
An unknown key or a bad value stops the run before round 1;
`python3 <plugin>/scripts/depth.py settings` shows what it reads.

## Layout

| Path | What |
|---|---|
| `.claude-plugin/plugin.json` | Plugin manifest |
| `.claude-plugin/marketplace.json` | Single-plugin local marketplace, so it installs from this repo |
| `agents/implementer.md` | Writes code and tests, runs the gate, reports |
| `agents/reviewer.md` | Read-only review; returns a verdict and findings |
| `skills/implement/SKILL.md` | The orchestrator |
| `skills/outcome/SKILL.md` | `/rumble:outcome`: add one Ledger outcome as `proposed` |
| `skills/retro/SKILL.md` | Post-merge capture: grade misses, post them on the PR, propose config edits through a PR |
| `scripts/retro_evidence.py` | Collects post-handoff commits and comments from people with write access; exit 10 means skip the retro |
| `scripts/depth.py` | Depth triage helper: `settings`, `minimum`, `resolve`, `sample` |
| `scripts/ledger.py` | Validates and updates the Ledger: `validate`, `add`, `approve`, `verify`, `regress` |
| `scripts/ledger_capture.py` | Stop hook logic: proposes outcomes from what the developer said this turn |
| `scripts/ledger_approve.py` | UserPromptSubmit hook logic: "approve O-NNN" in the developer's prompt |
| `scripts/spec_package.py` | Build package checker: `check`. Standalone, so it can be copied elsewhere |
| `tests/` | `unittest` tests for `scripts/` |
| `tests/fixtures/members/` | The example build package |
| `docs/package-contract.md` | The build package contract: fields, rules, output |
| `docs/plans/` | Design plans for past releases |
| `hooks/` | SessionStart hook that switches Rumble on where `.claude/rumble.md` exists; Stop and UserPromptSubmit hooks for Ledger capture and approval |
| `templates/rumble.md` | Starting point for a project's config |
| `templates/miss.md` | Format of one miss block in a rules PR body |

## License

MIT. See [LICENSE](LICENSE).
