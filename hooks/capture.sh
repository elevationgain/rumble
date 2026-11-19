#!/bin/sh
# Stop hook: propose Ledger outcomes from what the developer said this
# turn. The script checks for .claude/rumble.md itself. Never blocks.

python3 "$(dirname "$0")/../scripts/ledger_capture.py" || true
exit 0
