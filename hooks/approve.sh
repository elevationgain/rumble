#!/bin/sh
# UserPromptSubmit hook: "approve O-012" in the developer's own prompt
# approves that Ledger outcome. The script checks for .claude/rumble.md
# itself. Never blocks.

python3 "$(dirname "$0")/../scripts/ledger_approve.py" || true
exit 0
