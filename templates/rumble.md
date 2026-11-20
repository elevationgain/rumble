# Rumble config

Read by the Rumble implementer, reviewer and `/rumble:implement`. Keep it
short: point at the project's existing docs instead of restating them.

Rules added by `/rumble:retro` carry a `<!-- from #<N> -->` comment
pointing at the merged PR whose retro prompted them. Keep those comments.

## Base branch

main

## Branching and PRs

Follow CLAUDE.md. <!-- or spell out: branch naming, merge style -->

## Gate

Must pass before every review and before handoff:

```
npm run lint && npm test && npm run build && python3 <plugin>/scripts/ledger.py validate
```

Keep `<plugin>` as written: `/rumble:implement` substitutes the installed
Rumble plugin's path when it runs the gate. The last command fails on a
malformed Ledger entry, a duplicate ID, or a `verified` entry without
proof and evidence. A repo with no Ledger passes it.

## Extra layers

Slower checks, run only when the diff touches their area:

| Command | Run when | Needs |
|---|---|---|
| `npm run test:e2e` | user-facing flows change | — |

## Testing strategy

Source: `docs/testing.md` <!-- the doc the reviewer enforces, section if relevant -->

The rules, one per line, so the reviewer can check each one:

- New or changed logic ships with unit tests in the same diff
- Bug fixes start with a failing test
- No new skipped tests without a linked TODO

## Test layout

- Unit: `tests/` <!-- where each kind of test lives -->

## Review focus

Project-specific risks the reviewer should look hard at:

- <!-- e.g. auth gates, data deletion, timezone handling -->

## Depth

How much loop each run gets. With no `## Settings` section every run is
`standard`: implementer and an independent reviewer, up to 4 rounds. To
use it, remove the comment markers around the example. `#` starts a
comment, either a whole line or the end of one, and the next `##` heading
ends the section. An unknown key or a bad value stops the run before
round 1.

<!--
## Settings

profile: standard          # prototype | standard | critical: the default depth and the floor
critical_paths:            # path prefixes that force `critical`
  - src/auth/
  - supabase/migrations/
sample_rate: 0.2           # 0-1: share of light runs that also get an unannounced review
max_rounds: 4              # positive integer
-->

## Ledger

Outcomes live in `.claude/rumble/ledger.md`, one entry each:

```
### O-012 · A removed member loses access within 30 s
kind: never
status: approved
proof: tests/integration/gate.test.mjs › "O-012: removed member is locked out"
evidence: .claude/rumble/evidence/O-012.txt (gate output) · verified at a1b2c3d, 2026-11-19
origin: session 2026-11-19 ("deleting a members row should cut access")
```

`kind` is `never` or `does`; `status` is `proposed`, `approved`,
`verified`, `regressed` or `retired`; `none` marks an empty proof or
evidence; `notes:` is optional. Rumble proposes entries; only the
developer approves one ("approve O-012" in a prompt). Tests for an
outcome name its ID.

## Never

- <!-- e.g. touch production data, call live third-party APIs from tests -->
