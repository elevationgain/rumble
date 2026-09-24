# Rumble

A Claude Code plugin for an implement → review loop. One agent builds, a
fresh agent reviews against the project's testing strategy, they go back
and forth until the reviewer approves, then a PR goes to a human.

```
brief ─▶ implementer ─▶ commit ─▶ reviewer (fresh each round)
              ▲                        │
              └── CHANGES_REQUESTED ───┤
                                       ▼ APPROVE
                          full gate ─▶ PR ─▶ human
```

- **Up to 4 rounds.** The implementer can dispute a finding and the reviewer
  decides it. A finding still disputed after two rounds goes to the human
  as unresolved rather than looping.
- **The reviewer is read-only and independent.** It gets the brief and the
  diff, not the implementer's reasoning, and runs the checks itself.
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

```
/rumble:implement docs/roles-plan.md#phase-1
/rumble:implement add a 400 for non-integer ratings on the rating route
```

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
| `templates/rumble.md` | Starting point for a project's config |
