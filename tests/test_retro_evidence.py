"""Tests for scripts/retro_evidence.py.

Each test builds a throwaway origin (bare) and clone in a temp dir, puts a
PR head at refs/pull/<N>/head in the origin, and replaces `gh` with a stub
on PATH that serves fixture JSON.
"""

import json
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "retro_evidence.py"
PR = 42

GIT_ENV = {
    "GIT_AUTHOR_NAME": "Test Author",
    "GIT_AUTHOR_EMAIL": "author@example.com",
    "GIT_COMMITTER_NAME": "Test Author",
    "GIT_COMMITTER_EMAIL": "author@example.com",
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_NOSYSTEM": "1",
}

GH_STUB = textwrap.dedent(
    """\
    #!{python}
    import os, sys
    d = os.environ["GH_STUB_DIR"]
    args = sys.argv[1:]
    with open(os.path.join(d, "calls.log"), "a") as f:
        f.write(" ".join(args) + "\\n")
    if args[:2] == ["pr", "view"]:
        name = "pr.json"
    elif args[:1] == ["api"] and "/pulls/" in args[1] and args[1].endswith("/comments"):
        name = "inline.json"
    else:
        sys.stderr.write("gh stub: unexpected call: %r\\n" % args)
        sys.exit(2)
    sys.stdout.write(open(os.path.join(d, name)).read())
    """
)


def human(login):
    return {"login": login, "is_bot": False}


def bot(login):
    return {"login": login, "is_bot": True}


class RetroEvidenceTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.env = dict(os.environ, **GIT_ENV)

        stub_dir = self.tmp / "stub"
        stub_dir.mkdir()
        gh = stub_dir / "gh"
        gh.write_text(GH_STUB.format(python=sys.executable))
        gh.chmod(0o755)
        self.stub_dir = stub_dir
        self.env["GH_STUB_DIR"] = str(stub_dir)
        self.env["PATH"] = str(stub_dir) + os.pathsep + os.environ["PATH"]

        self.origin = self.tmp / "origin.git"
        self.git(self.tmp, "init", "--bare", "-q", "-b", "main", str(self.origin))
        self.repo = self.tmp / "repo"
        self.git(self.tmp, "init", "-q", "-b", "main", str(self.repo))
        self.git(self.repo, "remote", "add", "origin", str(self.origin))
        self.commit("app.py", "print('v1')\n", "initial")
        self.git(self.repo, "push", "-q", "origin", "main")

        # The Rumble loop's work, ending at the handoff commit (the run record).
        self.git(self.repo, "switch", "-q", "-c", "feat/x")
        self.commit("app.py", "print('v2')\n", "feature (round 1)")
        self.handoff = self.commit(
            ".claude/rumble/runs/r1.json", "{}\n", "rumble: record run r1"
        )

        self.inline = []
        self.reviews = []
        self.comments = []
        self.body = "Summary\n\nRumble run: 2026-09-24-feat-x · handoff {sha}\n"

    def tearDown(self):
        self._tmp.cleanup()

    # --- helpers -----------------------------------------------------------

    def git(self, cwd, *args):
        out = subprocess.run(
            ["git", *args], cwd=cwd, env=self.env, check=True,
            capture_output=True, text=True,
        )
        return out.stdout.strip()

    def commit(self, path, content, message):
        f = self.repo / path
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(content)
        self.git(self.repo, "add", path)
        self.git(self.repo, "commit", "-q", "-m", message)
        return self.git(self.repo, "rev-parse", "HEAD")

    def publish_head(self):
        self.git(self.repo, "push", "-q", "-f", "origin", f"HEAD:refs/pull/{PR}/head")

    def write_fixtures(self, body=None):
        if body is None:
            body = self.body.format(sha=self.handoff)
        pr = {
            "number": PR,
            "title": "Feature X",
            "url": f"https://github.com/o/r/pull/{PR}",
            "state": "MERGED",
            "body": body,
            "headRefName": "feat/x",
            "baseRefName": "main",
            "author": human("jules"),
            "reviews": self.reviews,
            "comments": self.comments,
        }
        (self.stub_dir / "pr.json").write_text(json.dumps(pr))
        # gh api --paginate prints one JSON array per page, back to back.
        half = len(self.inline) // 2
        pages = json.dumps(self.inline[:half]) + json.dumps(self.inline[half:])
        (self.stub_dir / "inline.json").write_text(pages)

    def run_script(self):
        if not (self.stub_dir / "pr.json").exists():
            self.write_fixtures()
        proc = subprocess.run(
            [sys.executable, str(SCRIPT), str(PR)], cwd=self.repo, env=self.env,
            capture_output=True, text=True,
        )
        try:
            data = json.loads(proc.stdout)
        except ValueError:
            self.fail(f"stdout is not JSON (exit {proc.returncode}): "
                      f"{proc.stdout!r} stderr={proc.stderr!r}")
        return proc.returncode, data

    # --- AC1: not a Rumble PR ------------------------------------------------

    def test_no_rumble_line_exits_10(self):
        self.publish_head()
        self.comments = [{"author": human("rev"), "body": "please rename", "url": "u"}]
        self.write_fixtures(body="Just a normal PR.\n")
        code, data = self.run_script()
        self.assertEqual(code, 10)
        self.assertFalse(data["act"])
        self.assertIsNone(data["run_id"])

    # --- AC2: head == handoff, no human comments ------------------------------

    def test_unchanged_and_silent_exits_10(self):
        self.publish_head()
        self.reviews = [{"author": human("rev"), "body": "", "state": "APPROVED"}]
        self.comments = [{"author": bot("github-actions"), "body": "CI passed", "url": "u"}]
        self.inline = [{"user": {"login": "ci[bot]", "type": "Bot"}, "body": "lint",
                        "path": "app.py", "line": 1, "html_url": "u"}]
        code, data = self.run_script()
        self.assertEqual(code, 10)
        self.assertFalse(data["act"])
        self.assertEqual(data["run_id"], "2026-09-24-feat-x")
        self.assertEqual(data["handoff"], self.handoff)
        self.assertEqual(data["head"], self.handoff)
        self.assertEqual(data["commits"], [])
        self.assertEqual(data["comments"], [])
        self.assertFalse(data["rebased"])

    def test_previous_retro_comment_is_not_evidence(self):
        self.publish_head()
        self.comments = [{"author": human("jules"),
                          "body": "<!-- rumble-retro -->\n| id | what |", "url": "u"}]
        code, data = self.run_script()
        self.assertEqual(code, 10)
        self.assertEqual(data["comments"], [])

    # --- AC3: post-handoff commit or human comment ----------------------------

    def test_post_handoff_commit_exits_0_with_commit_and_diff(self):
        fix = self.commit("app.py", "print('v3')\n", "human fix")
        self.publish_head()
        code, data = self.run_script()
        self.assertEqual(code, 0)
        self.assertTrue(data["act"])
        self.assertEqual(data["head"], fix)
        self.assertEqual([c["sha"] for c in data["commits"]], [fix])
        self.assertEqual(data["commits"][0]["subject"], "human fix")
        self.assertIn("+print('v3')", data["diff"])
        self.assertFalse(data["rebased"])

    def test_human_comments_exit_0_with_bots_filtered(self):
        self.publish_head()
        self.reviews = [
            {"author": human("rev"), "body": "Missing a test for 0", "state": "CHANGES_REQUESTED"},
            {"author": bot("copilot"), "body": "Looks fine", "state": "COMMENTED"},
        ]
        self.comments = [
            {"author": human("rev"), "body": "Why not reuse helper?", "url": "c1"},
            {"author": {"login": "renovate[bot]"}, "body": "noise", "url": "c2"},
        ]
        self.inline = [
            {"user": {"login": "rev", "type": "User"}, "body": "off by one",
             "path": "app.py", "line": 1, "html_url": "i1"},
            {"user": {"login": "rev", "type": "User"}, "body": "and here",
             "path": "app.py", "line": None, "original_line": 1, "html_url": "i2"},
            {"user": {"login": "coderabbit[bot]", "type": "Bot"}, "body": "bot",
             "path": "app.py", "line": 1, "html_url": "i3"},
        ]
        code, data = self.run_script()
        self.assertEqual(code, 0)
        self.assertEqual(data["commits"], [])
        got = sorted((c["kind"], c["author"], c["body"]) for c in data["comments"])
        self.assertEqual(got, [
            ("conversation", "rev", "Why not reuse helper?"),
            ("inline", "rev", "and here"),
            ("inline", "rev", "off by one"),
            ("review", "rev", "Missing a test for 0"),
        ])
        inline = [c for c in data["comments"] if c["kind"] == "inline"]
        self.assertEqual({c["path"] for c in inline}, {"app.py"})
        self.assertEqual({c["line"] for c in inline}, {1})

    # --- AC4: .claude/rumble/-only commits are no change ----------------------

    def test_commit_only_under_claude_rumble_exits_10(self):
        self.commit(".claude/rumble/runs/r1.json", '{"x": 1}\n', "touch run record")
        self.publish_head()
        code, data = self.run_script()
        self.assertEqual(code, 10)
        self.assertEqual(data["commits"], [])
        self.assertEqual(data["diff"], "")

    def test_diff_excludes_claude_rumble(self):
        self.commit(".claude/rumble/runs/r1.json", '{"x": 1}\n', "touch run record")
        self.commit("app.py", "print('v3')\n", "human fix")
        self.publish_head()
        code, data = self.run_script()
        self.assertEqual(code, 0)
        self.assertEqual([c["subject"] for c in data["commits"]], ["human fix"])
        self.assertNotIn(".claude/rumble", data["diff"])

    def test_merge_from_base_alone_is_no_change(self):
        # "Update branch" on GitHub: merges the base into the PR head.
        self.git(self.repo, "switch", "-q", "main")
        self.commit("other.py", "x = 1\n", "unrelated work on main")
        self.git(self.repo, "switch", "-q", "feat/x")
        self.git(self.repo, "merge", "-q", "--no-edit", "main")
        self.publish_head()
        code, data = self.run_script()
        self.assertEqual(code, 10)
        self.assertEqual(data["commits"], [])
        self.assertNotIn("other.py", data["diff"])

    # --- AC5: rebased branch ------------------------------------------------

    def rebase_away(self):
        # Rebuild the branch from main without the handoff commit in its history.
        self.git(self.repo, "switch", "-q", "-C", "feat/x", "main")
        self.commit("app.py", "print('v2 rebased')\n", "feature, rebased")

    def test_rebased_without_comments_exits_10(self):
        self.rebase_away()
        self.publish_head()
        code, data = self.run_script()
        self.assertEqual(code, 10)
        self.assertTrue(data["rebased"])
        self.assertEqual(data["commits"], [])
        self.assertEqual(data["diff"], "")

    def test_rebased_with_human_comment_exits_0_comments_only(self):
        self.rebase_away()
        self.publish_head()
        self.comments = [{"author": human("rev"), "body": "wrong approach", "url": "c"}]
        code, data = self.run_script()
        self.assertEqual(code, 0)
        self.assertTrue(data["rebased"])
        self.assertEqual(data["commits"], [])
        self.assertEqual(data["diff"], "")
        self.assertEqual([c["body"] for c in data["comments"]], ["wrong approach"])

    def test_unknown_handoff_sha_counts_as_rebased(self):
        self.commit("app.py", "print('v3')\n", "human fix")
        self.publish_head()
        self.write_fixtures(body=self.body.format(sha="0" * 40))
        code, data = self.run_script()
        self.assertEqual(code, 10)
        self.assertTrue(data["rebased"])

    # --- failures are neither 0 nor 10 ----------------------------------------

    def test_missing_pr_head_fails_loudly(self):
        self.write_fixtures()
        proc = subprocess.run(
            [sys.executable, str(SCRIPT), str(PR)], cwd=self.repo, env=self.env,
            capture_output=True, text=True,
        )
        self.assertNotIn(proc.returncode, (0, 10))


if __name__ == "__main__":
    unittest.main()
