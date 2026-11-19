"""Tests for scripts/ledger_approve.py, the UserPromptSubmit hook that approves
outcomes the developer names in their prompt.
"""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "ledger_approve.py"


def entry(num, status="proposed"):
    proof = "tests/x.py › O" if status == "verified" else "none"
    evidence = "e" if status == "verified" else "none"
    return (f"### O-{num:03d} · Outcome {num}\nkind: does\nstatus: {status}\n"
            f"proof: {proof}\nevidence: {evidence}\norigin: o\n\n")


class ApproveHookTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.project = Path(self._tmp.name)
        (self.project / ".claude" / "rumble").mkdir(parents=True)
        (self.project / ".claude" / "rumble.md").write_text("# Rumble config\n")
        self.ledger = self.project / ".claude" / "rumble" / "ledger.md"
        self.ledger.write_text(entry(3) + entry(7, "verified") + entry(12) + entry(13))

    def tearDown(self):
        self._tmp.cleanup()

    def run_hook(self, prompt, project=None):
        project = project or self.project
        stdin = json.dumps({"session_id": "s1", "cwd": str(project),
                            "hook_event_name": "UserPromptSubmit", "prompt": prompt})
        env = dict(os.environ, CLAUDE_PROJECT_DIR=str(project))
        proc = subprocess.run([sys.executable, str(SCRIPT)], input=stdin, env=env,
                              capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return proc

    def status(self, num):
        text = self.ledger.read_text()
        block = text.split(f"### O-{num:03d} ")[1]
        return block.split("status: ")[1].split("\n")[0]

    def test_approve_one(self):
        proc = self.run_hook("approve O-012")
        self.assertEqual(self.status(12), "approved")
        self.assertEqual(self.status(3), "proposed")
        self.assertIn("O-012", proc.stdout)

    def test_approve_several_at_once(self):
        self.run_hook("Looks right. Approve O-3, O-7 and O-12")
        self.assertEqual(self.status(3), "approved")
        self.assertEqual(self.status(12), "approved")
        self.assertEqual(self.status(13), "proposed")

    def test_non_proposed_entry_is_not_changed(self):
        proc = self.run_hook("approve O-7")
        self.assertEqual(self.status(7), "verified")
        self.assertIn("skipped", proc.stdout)

    def test_prompt_without_approval_changes_nothing(self):
        before = self.ledger.read_text()
        self.run_hook("what does O-12 mean? I don't approve of it yet")
        self.assertEqual(self.ledger.read_text(), before)

    def test_negated_or_asked_approval_changes_nothing(self):
        before = self.ledger.read_text()
        self.run_hook("Don't approve O-12 yet. Do not approve O-3. Never approve O-13!")
        self.run_hook("Should I approve O-3 and O-12? Not approve O-13, I think.")
        self.assertEqual(self.ledger.read_text(), before)

    def test_approval_next_to_a_negated_one_still_counts(self):
        self.run_hook("Don't approve O-12 yet. Approve O-3.")
        self.assertEqual(self.status(3), "approved")
        self.assertEqual(self.status(12), "proposed")

    def test_repo_without_rumble_config_is_a_no_op(self):
        (self.project / ".claude" / "rumble.md").unlink()
        before = self.ledger.read_text()
        self.run_hook("approve O-012")
        self.assertEqual(self.ledger.read_text(), before)

    def test_bad_input_still_exits_zero(self):
        env = dict(os.environ, CLAUDE_PROJECT_DIR=str(self.project))
        proc = subprocess.run([sys.executable, str(SCRIPT)], input="nope", env=env,
                              capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0)


if __name__ == "__main__":
    unittest.main()
