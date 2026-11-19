#!/usr/bin/env python3
"""UserPromptSubmit hook: approve Ledger outcomes the developer names.

Reads the hook input (JSON on stdin). Where .claude/rumble.md exists and
the developer's prompt says "approve O-012", or several at once ("approve
O-3, O-7 and O-12"), runs `ledger.approve` on those IDs and prints what
it did, which Claude Code adds to the session as context. Only text the
developer typed reaches this hook, so a model can't approve an outcome.
Always exits 0. Standard library only.
"""

import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ledger  # noqa: E402

ID = r"O-\d+"
APPROVE = re.compile(rf"\bapprove\s+({ID}(?:\s*(?:,|&|and)\s*(?:and\s+)?{ID})*)", re.I)


def main():
    try:
        data = json.load(sys.stdin)
        root = Path(os.environ.get("CLAUDE_PROJECT_DIR") or data.get("cwd") or ".")
        if not (root / ".claude" / "rumble.md").is_file():
            return 0
        ids = [oid for m in APPROVE.finditer(data.get("prompt") or "")
               for oid in re.findall(ID, m.group(1), re.I)]
        if ids:
            try:
                messages, _ = ledger.approve(root, ids)
            except ledger.Invalid as e:
                messages = [f"nothing approved, the ledger is invalid: {e}"]
            print("Rumble Ledger: " + "; ".join(messages))
    except Exception as e:  # never block the prompt
        print(f"rumble approve: {e}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
