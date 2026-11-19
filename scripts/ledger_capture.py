#!/usr/bin/env python3
"""Stop hook: propose Ledger outcomes from what the developer said this turn.

Reads the hook input (JSON on stdin) and, only where .claude/rumble.md
exists, reads the developer's messages from `transcript_path` that come
after the last one already captured. Every sentence with a trigger phrase
("it should", "should never", "never", "make sure", "must", "must not"),
other than a question, goes through `ledger.add` as `proposed`, with
`kind: never` for "never"/"must not" and the sentence and its date as
origin. Assistant text, tool results, meta messages, compaction summaries
and slash-command invocations are not the developer and are ignored.

The last captured message's uuid is kept in `<transcript_path>.rumble-captured`,
so the same turn is never captured twice. A resumed or forked session that
writes a new transcript file carrying the old history reads that history
again; `ledger.add` absorbs exact repeats, but an entry the developer has
since reworded comes back as a new `proposed` one. Deterministic: no model call.
Always exits 0 and prints nothing; this hook must never block a session.
Standard library only.
"""

import datetime
import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ledger  # noqa: E402

TRIGGER = re.compile(r"\b(it should|should never|never|make sure|must not|must)\b", re.I)
NEVER = re.compile(r"\b(never|must not)\b", re.I)
SENTENCE_END = re.compile(r"(?<=[.!?])\s+|\n+")
FENCE = re.compile(r"```.*?```", re.S)
REMINDER = re.compile(r"<system-reminder>.*?</system-reminder>", re.S)


def developer_text(entry):
    """The developer's own typed text in a transcript entry, or None."""
    if entry.get("type") != "user" or any(entry.get(flag) for flag in (
            "isMeta", "isSidechain", "isCompactSummary", "isVisibleInTranscriptOnly")):
        return None
    content = (entry.get("message") or {}).get("content")
    if isinstance(content, list):
        if any(b.get("type") == "tool_result" for b in content if isinstance(b, dict)):
            return None
        content = "\n".join(b.get("text", "") for b in content
                            if isinstance(b, dict) and b.get("type") == "text")
    if not isinstance(content, str):
        return None
    content = REMINDER.sub("", content).strip()
    if content.startswith(("<command-", "<local-command-")):
        return None
    return content


def statements(text):
    """(statement, quote, kind) for each sentence with a trigger phrase."""
    for sentence in SENTENCE_END.split(FENCE.sub(" ", text)):
        quote = sentence.strip()
        if not quote or quote.endswith("?") or not TRIGGER.search(quote):
            continue
        statement = quote.rstrip(".!;:, ")
        yield statement, quote, "never" if NEVER.search(quote) else "does"


def capture(data):
    root = Path(os.environ.get("CLAUDE_PROJECT_DIR") or data.get("cwd") or ".")
    if not (root / ".claude" / "rumble.md").is_file():
        return
    transcript = Path(data["transcript_path"])
    state = Path(str(transcript) + ".rumble-captured")
    done = state.read_text().strip() if state.exists() else None

    messages = []
    for line in transcript.read_text().splitlines():
        entry = json.loads(line)
        text = developer_text(entry)
        if text is None:
            continue
        if entry.get("uuid") == done:
            messages = []
            continue
        messages.append((entry, text))
    if not messages:
        return

    for entry, text in messages:
        date = (entry.get("timestamp") or "")[:10] or datetime.date.today().isoformat()
        for statement, quote, kind in statements(text):
            ledger.add(root, statement, kind, f'session {date} ("{quote}")')
    state.write_text(messages[-1][0].get("uuid") or "")


def main():
    try:
        capture(json.load(sys.stdin))
    except Exception as e:  # never block the session
        print(f"rumble capture: {e}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
