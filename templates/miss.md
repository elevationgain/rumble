---
date:             # YYYY-MM-DD
run_id:           # from .claude/rumble/runs/
pr:               # PR number
category:         # Wrong | Gap | Override
severity:         # high | medium | low
escaped_because:  # rule-missing | reviewer-missed | brief-thin | human-knowledge
recurrence:       # first-seen | seen-before (link prior entries)
applied_edit:     # the rumble.md line added, or "none"
---

## What

<What the loop got wrong, missed, or had overridden.>

## Evidence

<The post-handoff change or the review comment. Symbols and repo-relative
paths, not line numbers.>

## Why the reviewer didn't catch it

<Which rule should have covered it, or why none did.>

## Proposed edit

<A concrete .claude/rumble.md rule (or a plugin prompt change, for
reviewer-missed) that would catch this next time. A proposal until the
human approves it.>
