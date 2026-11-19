#!/usr/bin/env python3
"""UserPromptSubmit hook: approve Ledger outcomes the developer names.

Reads the hook input (JSON on stdin). Where .claude/rumble.md exists and
the developer's prompt says "approve O-012", or several at once ("approve
O-3, O-7 and O-12"), runs `ledger.approve` on those IDs and prints what
it did, which Claude Code adds to the session as context. A question
("should I approve O-3?") or a negated approval ("don't approve O-12",
"not"/"never approve") approves nothing. Only text the developer typed
reaches this hook, so a model can't approve an outcome.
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
NEGATED = re.compile(r"\b(?:don['’]?t|do not|not|never)\s+$", re.I)
SENTENCE = re.compile(r"[^.!?\n]*(?:[.!?]+|\n|$)")


def approved_ids(prompt):
    """The IDs the prompt approves, skipping questions and negated approvals."""
    ids = []
    for sentence in SENTENCE.findall(prompt):
        if sentence.rstrip().endswith("?"):
            continue
        for m in APPROVE.finditer(sentence):
            if not NEGATED.search(sentence[:m.start()]):
                ids += re.findall(ID, m.group(1), re.I)
    return ids


def main():
    try:
        data = json.load(sys.stdin)
        root = Path(os.environ.get("CLAUDE_PROJECT_DIR") or data.get("cwd") or ".")
        if not (root / ".claude" / "rumble.md").is_file():
            return 0
        ids = approved_ids(data.get("prompt") or "")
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
