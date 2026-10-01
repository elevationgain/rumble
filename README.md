# Rumble

A Claude Code plugin for an implement → review loop. One agent builds, a
fresh agent reviews against the project's testing strategy, they go back
and forth until the reviewer approves, then a PR goes to a human.

```
brief ─┬─ split ─▶ test writer ─▶ commit tests
       │                ▲              │ test paths
       │                │              ▼
       └─ inline ───────┼───────▶ implementer ─▶ commit ─▶ reviewer (fresh each round)
                        │              ▲                       │
                        │              └── code findings ──────┤ CHANGES_REQUESTED
                        └───────────────── test findings ──────┤ (split mode routes each)
                                                               ▼ APPROVE
                          full gate ─▶ PR ─▶ human ─▶ merge
                                                        │
                              retro_evidence.py (in CI) ◀┘
                                 │ exit 0         │ exit 10
                                 ▼                ▼
                   /rumble:retro --auto        nothing
                                 │
               grading comment + rumble-retro label on the merged PR
                                 │ rules proposed?
                                 ▼
          chore/rumble-retro-<N> PR ─▶ human merges ─▶ .claude/rumble.md
```

- **Up to 4 rounds.** The implementer can dispute a finding and the reviewer
  decides it. A finding still disputed after two rounds goes to the human
  as unresolved rather than looping.
- **The reviewer is read-only and independent.** It gets the brief and the
  diff, not the implementer's reasoning, and runs the checks itself.
- **Tests are load-bearing, not decoration.** New tests need red-before-green
  evidence; an existing test can't be edited without a declared reason. The
  reviewer treats an undeclared test change or a test with no red evidence
  as blocking.
- **Tests come from someone who hasn't seen the code.** When a brief
  adds or changes behavior, it says `Tests: split` and a separate test
  writer writes the tests first, from the brief alone. The orchestrator
  commits them, and they're frozen for the implementer: it can add its
  own tests for internals, but it disputes a test-writer test rather than
  editing it. The reviewer rules on the dispute, tags each finding for
  the test writer or the implementer, and checks every acceptance
  criterion has a test; the orchestrator routes findings by that tag. Prompt-, doc- and config-only briefs
  say `Tests: inline` and run with no test writer.
- **The loop never merges.**

## Install

```
/plugin marketplace add elevationgain/rumble
/plugin install rumble@rumble
```

To work on Rumble itself, point the marketplace at a local clone
(`/plugin marketplace add ~/Projects/rumble`), or run
`claude --plugin-dir ~/Projects/rumble`.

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

## Learning from misses

Each run commits a record to `.claude/rumble/runs/<run_id>.json`: rounds,
findings, the verdict, the test mode and test disputes, and the plugin
version and config hash it ran under. The PR body carries a `Rumble run: <id> · handoff <sha>` line.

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

Run it by hand with `/rumble:retro <PR#>` (you grade each miss before
anything is posted), or let the workflow run it on every merge.

### The retro workflow

1. Copy `templates/rumble-retro.yml` to `.github/workflows/rumble-retro.yml`.
2. Add an `ANTHROPIC_API_KEY` repository secret.
3. Settings → Actions → General: allow GitHub Actions to create pull
   requests, so the workflow can open the rules PR.

On each merged PR, `scripts/retro_evidence.py` decides first. Only
commits after handoff and comments from the repo's owners, members and
collaborators count; bots and anyone else are ignored, so a stranger's
comment on a public repo can't start a paid run or steer it. A PR with
no `Rumble run:` line, or one that merged as handed off with no such
comments, stops there: no model call, no output. Otherwise Claude Code
runs `/rumble:retro <PR#> --auto` headless in `--restricted` mode: it
reads only the checkout, the evidence and the plugin, runs only
read-only `gh` and `git` commands, and writes its results to files. A
step with no model posts the grading comment and adds the label; a
second job with no model applies only the `.claude/rumble.md` change and
opens the rules PR. Nothing is pushed to the base branch. The model spend is capped with
`--max-budget-usd`; set `RUMBLE_REF` to pin the Rumble version.

PRs opened with the default `GITHUB_TOKEN` don't trigger other
workflows, so CI won't run on the rules PR on its own. Close and reopen
it, or push to it, to start CI.

Aggregate runs with `jq -s . .claude/rumble/runs/*.json`. Round-1
approval rate and misses per retro are the numbers to watch.

## Per-project config

Each project keeps a `.claude/rumble.md` with its base branch, gate
commands, slower test layers, testing-strategy rules, test layout, review
focus and "never" list. See `templates/rumble.md`. If a project has none,
the first run drafts one from its `CLAUDE.md`, CI and scripts for you to
approve.

## Layout

| Path | What |
|---|---|
| `.claude-plugin/plugin.json` | Plugin manifest |
| `.claude-plugin/marketplace.json` | Single-plugin local marketplace, so it installs from this repo |
| `agents/test-writer.md` | Split mode: writes the tests from the brief before the code exists, reports each one red |
| `agents/implementer.md` | Writes code and tests, runs the gate, reports |
| `agents/reviewer.md` | Read-only review; returns a verdict and findings |
| `skills/implement/SKILL.md` | The orchestrator |
| `skills/retro/SKILL.md` | Post-merge capture: grade misses, post them on the PR, propose config edits through a PR |
| `scripts/retro_evidence.py` | Collects post-handoff commits and comments from people with write access; exit 10 means skip the retro |
| `tests/` | `unittest` tests for `scripts/` |
| `hooks/` | SessionStart hook that switches Rumble on where `.claude/rumble.md` exists |
| `templates/rumble.md` | Starting point for a project's config |
| `templates/miss.md` | Format of one miss block in a rules PR body |
| `templates/rumble-retro.yml` | GitHub workflow that runs the retro when a Rumble PR merges |
