"""Tests for scripts/ledger_capture.py, the Stop hook that proposes outcomes.

Each test builds a throwaway project and a transcript fixture in a temp dir
and feeds the script the hook input on stdin.
"""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "ledger_capture.py"


def user(uuid, content, ts="2026-11-19T10:00:00.000Z", **extra):
    return {"type": "user", "uuid": uuid, "timestamp": ts,
            "message": {"role": "user", "content": content}, **extra}


def assistant(uuid, text):
    return {"type": "assistant", "uuid": uuid, "timestamp": "2026-11-19T10:00:05.000Z",
            "message": {"role": "assistant", "content": [{"type": "text", "text": text}]}}


def tool_result(uuid, text):
    return user(uuid, [{"type": "tool_result", "tool_use_id": "t1", "content": text}])


class CaptureTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.project = self.tmp / "project"
        (self.project / ".claude").mkdir(parents=True)
        (self.project / ".claude" / "rumble.md").write_text("# Rumble config\n")
        self.ledger = self.project / ".claude" / "rumble" / "ledger.md"
        self.transcript = self.tmp / "session.jsonl"

    def tearDown(self):
        self._tmp.cleanup()

    def write_transcript(self, *entries):
        self.transcript.write_text("".join(json.dumps(e) + "\n" for e in entries))

    def run_hook(self, stdin=None, project=None):
        project = project or self.project
        if stdin is None:
            stdin = json.dumps({
                "session_id": "s1", "transcript_path": str(self.transcript),
                "cwd": str(project), "hook_event_name": "Stop",
                "stop_hook_active": False,
            })
        env = dict(os.environ, CLAUDE_PROJECT_DIR=str(project))
        proc = subprocess.run([sys.executable, str(SCRIPT)], input=stdin, env=env,
                              capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return proc

    def entries(self):
        text = self.ledger.read_text()
        return [block for block in text.split("\n### ")[1:]]

    def test_trigger_phrases_become_proposed_entries_with_the_quote(self):
        self.write_transcript(
            user("u1", "Add CSV export. It should include the header row. "
                       "Never write a file outside the export dir."),
            assistant("a1", "Done. It should work now and must never fail."),
        )
        self.run_hook()
        text = self.ledger.read_text()
        self.assertIn("· It should include the header row\nkind: does\nstatus: proposed\n", text)
        self.assertIn('origin: session 2026-11-19 ("It should include the header row.")', text)
        self.assertIn("· Never write a file outside the export dir\nkind: never\n"
                      "status: proposed\n", text)
        self.assertNotIn("work now", text)
        self.assertEqual(len(self.entries()), 2)
        self.assertNotIn("status: approved", text)

    def test_other_trigger_phrases(self):
        self.write_transcript(user("u1", [{"type": "text", "text":
            "Make sure the export is UTF-8.\nUploads must not exceed 10 MB! "
            "The API must return 404 for unknown ids. Rows should never be dropped."}]))
        self.run_hook()
        text = self.ledger.read_text()
        self.assertIn("· Make sure the export is UTF-8\nkind: does\n", text)
        self.assertIn("· Uploads must not exceed 10 MB\nkind: never\n", text)
        self.assertIn("· The API must return 404 for unknown ids\nkind: does\n", text)
        self.assertIn("· Rows should never be dropped\nkind: never\n", text)

    def test_running_twice_on_the_same_turn_adds_nothing(self):
        self.write_transcript(user("u1", "It should include the header row."))
        self.run_hook()
        before = self.ledger.read_text()
        self.run_hook()
        self.assertEqual(self.ledger.read_text(), before)

    def test_only_the_new_turn_is_captured(self):
        self.write_transcript(user("u1", "It should include the header row."))
        self.run_hook()
        # The developer rewords the captured entry; the old turn must not come back.
        self.ledger.write_text(self.ledger.read_text().replace(
            "It should include the header row\n", "Exports start with a header row\n"))
        self.write_transcript(
            user("u1", "It should include the header row."),
            assistant("a1", "ok"),
            user("u2", "Never drop rows.", ts="2026-11-20T09:00:00.000Z"),
        )
        self.run_hook()
        text = self.ledger.read_text()
        self.assertNotIn("It should include the header row\n", text)
        self.assertIn('· Never drop rows\nkind: never\nstatus: proposed\n', text)
        self.assertIn('origin: session 2026-11-20 ("Never drop rows.")', text)

    def test_no_trigger_phrase_leaves_the_ledger_untouched(self):
        self.write_transcript(user("u1", "Add a CSV export button, please."),
                              assistant("a1", "It should never fail."))
        self.run_hook()
        self.assertFalse(self.ledger.exists())

    def test_tool_results_meta_and_commands_are_not_the_developer(self):
        self.write_transcript(
            tool_result("u1", "It should never be seen."),
            user("u2", "It must be ignored as meta.", isMeta=True),
            user("u3", "<command-name>/rumble:outcome</command-name>\n"
                       "<command-args>it should be a command</command-args>"),
            user("u4", "Questions should never count?"),
        )
        self.run_hook()
        self.assertFalse(self.ledger.exists())

    def test_compaction_summary_is_not_the_developer(self):
        self.write_transcript(
            user("u1", "This session is being continued from a previous conversation. "
                       "The tests must pass before handoff. You should never push to main.",
                 isCompactSummary=True, isVisibleInTranscriptOnly=True),
            user("u2", "Summary: it should be skipped too.", isVisibleInTranscriptOnly=True),
        )
        self.run_hook()
        self.assertFalse(self.ledger.exists())

    def test_existing_entry_absorbs_a_duplicate(self):
        self.ledger.parent.mkdir(parents=True)
        self.ledger.write_text(
            "### O-004 · It should include the header row\nkind: does\nstatus: approved\n"
            "proof: none\nevidence: none\norigin: manual 2026-11-18\n")
        self.write_transcript(user("u1", "it should include the header row"))
        self.run_hook()
        text = self.ledger.read_text()
        self.assertNotIn("O-005", text)
        self.assertIn("status: approved\n", text)
        self.assertIn('origin: manual 2026-11-18 · session 2026-11-19 '
                      '("it should include the header row")', text)

    def test_repo_without_rumble_config_is_a_no_op(self):
        bare = self.tmp / "bare"
        bare.mkdir()
        self.write_transcript(user("u1", "It should include the header row."))
        self.run_hook(project=bare)
        self.assertFalse((bare / ".claude").exists())

    def test_bad_input_still_exits_zero(self):
        self.run_hook(stdin="not json")
        self.transcript.write_text("{broken\n")
        self.run_hook()
        self.assertFalse(self.ledger.exists())


if __name__ == "__main__":
    unittest.main()
