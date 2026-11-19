"""Tests for scripts/ledger.py.

Each test runs the script in a throwaway directory built in a temp dir, with
the Ledger at .claude/rumble/ledger.md under it.
"""

import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "ledger.py"

GOOD = textwrap.dedent(
    """\
    # Outcome Ledger

    Some prose before the first entry is fine.

    ### O-001 · A removed member loses access within 30 s
    kind: never
    status: verified
    proof: tests/gate.test.mjs › "removed member is locked out"
    evidence: .claude/rumble/evidence/O-001.txt (gate output) · verified at a1b2c3d, 2026-11-19
    origin: session 2026-11-19 ("deleting a members row should cut access")
    notes: checked against the staging project

    ### O-002 · Exports include every row
    kind: does
    status: proposed
    proof: none
    evidence: none
    origin: session 2026-11-19 ("it should export every row")
    """
)


def entry(num, title="Something holds", kind="does", status="proposed",
          proof="none", evidence="none", origin="session 2026-11-19 (\"x\")"):
    return (f"### O-{num:03d} · {title}\nkind: {kind}\nstatus: {status}\n"
            f"proof: {proof}\nevidence: {evidence}\norigin: {origin}\n")


class LedgerTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.ledger = self.root / ".claude" / "rumble" / "ledger.md"

    def tearDown(self):
        self._tmp.cleanup()

    def write(self, text):
        self.ledger.parent.mkdir(parents=True, exist_ok=True)
        self.ledger.write_text(text)

    def run_script(self, *args):
        return subprocess.run(
            [sys.executable, str(SCRIPT), *args], cwd=self.root,
            capture_output=True, text=True,
        )

    def status_of(self, oid):
        lines = self.ledger.read_text().splitlines()
        i = next(i for i, l in enumerate(lines) if l.startswith(f"### {oid} "))
        return dict(l.split(": ", 1) for l in lines[i + 1:i + 7] if ": " in l)["status"]

    # --- validate ------------------------------------------------------------

    def test_well_formed_ledger_passes(self):
        self.write(GOOD)
        proc = self.run_script("validate")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

    def test_missing_ledger_is_valid(self):
        proc = self.run_script("validate")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

    def test_validate_takes_a_path(self):
        other = self.root / "elsewhere.md"
        other.write_text(entry(1, kind="sometimes"))
        self.write(GOOD)
        proc = self.run_script("validate", str(other))
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("sometimes", proc.stdout + proc.stderr)

    def assert_invalid(self, text, *needles):
        self.write(text)
        proc = self.run_script("validate")
        out = proc.stdout + proc.stderr
        self.assertNotEqual(proc.returncode, 0, out)
        for needle in needles:
            self.assertIn(needle, out)

    def test_bad_header_fails(self):
        self.assert_invalid(entry(1) + "\n### O-2 - missing separator\nkind: does\n",
                            "O-2 - missing separator")

    def test_unknown_kind_fails(self):
        self.assert_invalid(entry(1, kind="sometimes"), "O-001", "sometimes")

    def test_unknown_status_fails(self):
        self.assert_invalid(entry(1, status="done"), "O-001", "done")

    def test_missing_required_field_fails(self):
        text = entry(1).replace("origin: session 2026-11-19 (\"x\")\n", "")
        self.assert_invalid(text, "O-001", "origin")

    def test_stray_line_in_entry_fails(self):
        self.assert_invalid(entry(1) + "this line is not a field\n",
                            "this line is not a field")

    def test_duplicate_id_fails(self):
        self.assert_invalid(entry(1) + "\n" + entry(1, title="Another"),
                            "O-001", "duplicate")

    def test_verified_without_proof_fails(self):
        self.assert_invalid(
            entry(1, status="verified", evidence=".claude/rumble/evidence/O-001.txt"),
            "O-001", "proof")

    def test_verified_without_evidence_fails(self):
        self.assert_invalid(entry(1, status="verified", proof="tests/x.py › O-001"),
                            "O-001", "evidence")

    # --- add -----------------------------------------------------------------

    def test_add_creates_ledger_with_first_id(self):
        proc = self.run_script("add", "--kind", "does", "--origin",
                               "session 2026-11-19 (\"it should export rows\")",
                               "It should export rows")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("O-001", proc.stdout)
        text = self.ledger.read_text()
        self.assertIn("### O-001 · It should export rows\n", text)
        self.assertIn("status: proposed\n", text)
        self.assertIn("origin: session 2026-11-19 (\"it should export rows\")\n", text)
        self.assertEqual(self.run_script("validate").returncode, 0)

    def test_add_uses_next_free_id(self):
        self.write(entry(1) + "\n" + entry(7, title="Seventh"))
        proc = self.run_script("add", "--kind", "never", "--origin", "o", "Never drop rows")
        self.assertIn("O-008", proc.stdout)
        self.assertIn("### O-008 · Never drop rows\nkind: never\nstatus: proposed\n",
                      self.ledger.read_text())

    def test_add_merges_a_duplicate_into_the_existing_entry(self):
        self.write(entry(3, title="Exports include every row", status="approved",
                         origin="session 2026-11-18 (\"a\")"))
        proc = self.run_script("add", "--kind", "does", "--origin",
                               "session 2026-11-19 (\"b\")", "exports include  EVERY row!")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("O-003", proc.stdout)
        text = self.ledger.read_text()
        self.assertNotIn("O-004", text)
        self.assertIn("origin: session 2026-11-18 (\"a\") · session 2026-11-19 (\"b\")\n", text)
        self.assertEqual(self.status_of("O-003"), "approved")

    def test_add_same_statement_and_origin_changes_nothing(self):
        self.write(entry(1, title="Exports include every row", origin="o1"))
        before = self.ledger.read_text()
        self.run_script("add", "--kind", "does", "--origin", "o1", "Exports include every row.")
        self.assertEqual(self.ledger.read_text(), before)

    def test_add_does_not_merge_a_different_statement(self):
        self.write(entry(1, title="Exports include every row"))
        self.run_script("add", "--kind", "does", "--origin", "o", "Exports include every column")
        self.assertIn("### O-002 · Exports include every column", self.ledger.read_text())

    def test_add_refuses_an_invalid_ledger(self):
        self.write(entry(1, kind="sometimes"))
        before = self.ledger.read_text()
        proc = self.run_script("add", "--kind", "does", "--origin", "o", "New thing")
        self.assertNotEqual(proc.returncode, 0)
        self.assertEqual(self.ledger.read_text(), before)

    # --- approve -------------------------------------------------------------

    def test_approve_moves_proposed_to_approved(self):
        self.write(entry(12))
        proc = self.run_script("approve", "O-012")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(self.status_of("O-012"), "approved")

    def test_approve_several_and_skips_non_proposed(self):
        self.write(entry(3) + "\n" + entry(7, status="verified", proof="p", evidence="e")
                   + "\n" + entry(12) + "\n" + entry(13, status="retired"))
        proc = self.run_script("approve", "O-3", "O-7", "O-12", "O-13")
        self.assertEqual(self.status_of("O-003"), "approved")
        self.assertEqual(self.status_of("O-012"), "approved")
        self.assertEqual(self.status_of("O-007"), "verified")
        self.assertEqual(self.status_of("O-013"), "retired")
        self.assertIn("O-007", proc.stdout)
        self.assertIn("skipped", proc.stdout)

    def test_approve_unknown_id_is_reported(self):
        self.write(entry(1))
        proc = self.run_script("approve", "O-099")
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("O-099", proc.stdout + proc.stderr)

    # --- verify / regress (handoff) ------------------------------------------

    def gate_output(self):
        out = self.root / "gate.txt"
        out.write_text("test_o012_locked_out (O-012) ... ok\nOK\n")
        return out

    def test_passing_test_ends_verified_with_evidence_and_sha(self):
        self.write(entry(12, status="approved", proof="tests/test_gate.py › O-012"))
        proc = self.run_script("verify", "O-012", "--sha", "a1b2c3d4e5f6",
                               "--output", str(self.gate_output()))
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual(self.status_of("O-012"), "verified")
        evidence = self.root / ".claude" / "rumble" / "evidence" / "O-012.txt"
        self.assertEqual(evidence.read_text(), self.gate_output().read_text())
        text = self.ledger.read_text()
        self.assertRegex(text, r"evidence: \.claude/rumble/evidence/O-012\.txt .*a1b2c3d")
        self.assertEqual(self.run_script("validate").returncode, 0)

    def test_failing_test_ends_regressed(self):
        self.write(entry(12, status="verified", proof="tests/test_gate.py › O-012",
                         evidence=".claude/rumble/evidence/O-012.txt"))
        proc = self.run_script("regress", "O-012")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual(self.status_of("O-012"), "regressed")

    def test_regressed_goes_back_to_verified_at_a_new_sha(self):
        self.write(entry(12, status="regressed", proof="tests/test_gate.py › O-012",
                         evidence=".claude/rumble/evidence/O-012.txt · verified at 0000000"))
        self.run_script("verify", "O-012", "--sha", "fedcba987654",
                        "--output", str(self.gate_output()))
        self.assertEqual(self.status_of("O-012"), "verified")
        self.assertIn("fedcba9", self.ledger.read_text())

    def test_verify_needs_proof(self):
        self.write(entry(12, status="approved"))
        proc = self.run_script("verify", "O-012", "--sha", "a1b2c3d",
                               "--output", str(self.gate_output()))
        self.assertNotEqual(proc.returncode, 0)
        self.assertEqual(self.status_of("O-012"), "approved")

    def test_verify_and_regress_leave_proposed_alone(self):
        self.write(entry(12, proof="tests/test_gate.py › O-012"))
        self.run_script("verify", "O-012", "--sha", "a1b2c3d",
                        "--output", str(self.gate_output()))
        self.run_script("regress", "O-012")
        self.assertEqual(self.status_of("O-012"), "proposed")


if __name__ == "__main__":
    unittest.main()
