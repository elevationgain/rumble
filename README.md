# Rumble

A Claude Code plugin for an implement → review loop. One agent builds, a
fresh agent reviews against the project's testing strategy, they go back
and forth until the reviewer approves, then a PR goes to a human.

```
brief ─▶ implementer ─▶ commit ─▶ reviewer (fresh each round)
              ▲                        │
              └── CHANGES_REQUESTED ───┤
                                       ▼ APPROVE
                          full gate ─▶ PR ─▶ human ─▶ merge
                                                        │
        .claude/rumble.md ◀── approved edits ◀── /rumble:retro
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
findings, the verdict, and the plugin version and config hash it ran
under. The PR body carries a `Rumble run: <id> · handoff <sha>` line.

After the PR merges, run `/rumble:retro <PR#>`. It reads what the human
changed after handoff and what they commented, sorts each correction
(Wrong / Gap / Override, and why the reviewer let it through), and asks
you to grade them. Confirmed misses go to `.claude/rumble/misses/`, and
misses that no rule covered become proposed `.claude/rumble.md` edits,
applied only if you approve them. The agents never read the misses
folder; only the rules you approved reach them.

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
| `agents/implementer.md` | Writes code and tests, runs the gate, reports |
| `agents/reviewer.md` | Read-only review; returns a verdict and findings |
| `skills/implement/SKILL.md` | The orchestrator |
| `skills/retro/SKILL.md` | Post-merge capture: grade misses, propose config edits |
| `hooks/` | SessionStart hook that switches Rumble on where `.claude/rumble.md` exists |
| `templates/rumble.md` | Starting point for a project's config |
| `templates/miss.md` | One graded miss, written by `/rumble:retro` |
