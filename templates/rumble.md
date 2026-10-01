# Rumble config

Read by the Rumble test writer, implementer, reviewer and
`/rumble:implement`. Keep it short: point at the project's existing docs
instead of restating them.

Rules added by `/rumble:retro` carry a `<!-- from #<N> -->` comment
pointing at the merged PR whose retro prompted them. Keep those comments.

## Base branch

main

## Branching and PRs

Follow CLAUDE.md. <!-- or spell out: branch naming, merge style -->

## Gate

Must pass before every review and before handoff:

```
npm run lint && npm test && npm run build
```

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

## Never

- <!-- e.g. touch production data, call live third-party APIs from tests -->
