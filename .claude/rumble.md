# Rumble config

Read by the Rumble implementer, reviewer and `/rumble:implement`. This repo
is Rumble itself: a Claude Code plugin made of agent and skill prompts
(Markdown), a SessionStart hook (POSIX sh), templates, and any helper
scripts.

## Base branch

main

## Branching and PRs

`<type>/<short-description>` off an up-to-date `main`. Squash-merge. PRs
go to `elevationgain/rumble`; `gh` here uses `GH_CONFIG_DIR=~/.config/gh-personal`.

## Gate

Must pass before every review and before handoff:

```
jq empty .claude-plugin/*.json && sh -n hooks/*.sh && python3 -m unittest discover -s tests -v && { ! command -v claude >/dev/null || claude plugin validate . ; }
```

## Extra layers

| Command | Run when | Needs |
|---|---|---|
| `npx --yes @action-validator/cli <file>` or `actionlint` | a workflow YAML is added or changed | network (npx) or actionlint |

## Testing strategy

- Every helper script ships with `unittest` tests in `tests/`, run against
  throwaway git repos built in a temp dir, never against this repo's history
- Script logic that decides whether to call a model (and spend money) is
  tested for both the "do nothing" and "act" paths
- Tests use only the Python standard library
- Prompt-only changes (agents, skills) need no tests, but every file path,
  field name and command they mention must exist or be created in the same diff

## Test layout

- `tests/test_<script>.py`, one per script in `scripts/`

## Review focus

- Consistency across files: a field, path or output shape named in one
  prompt must match every other prompt, template and script that uses it
- The human-approval boundary: nothing may write to a project's
  `.claude/rumble.md` except through a change a human merges
- Secrets and cost in CI: API keys only from repo secrets, never echoed;
  no model call when there's nothing to review
- Bump `.claude-plugin/plugin.json` version when agent/skill behavior changes
- A new or changed instruction must not contradict an existing rule
  elsewhere in the same prompt or in another prompt (e.g. "amend commits"
  next to "never force-push")

## Never

- Use anything tied to Cricut accounts (emails, credentials, logins)
- Apply a rule to `.claude/rumble.md` without a human merge
- Add third-party dependencies to scripts (stdlib only)
