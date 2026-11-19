"""Tests for scripts/version_check.py and its call in hooks/session-start.sh.

Each test builds a throwaway origin (bare) whose main holds a
`.claude-plugin/plugin.json`, a clone of it (so `origin/main` exists), and
a fake installed plugin root with its own `plugin.json`.
"""

import importlib.util
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SCRIPT = REPO / "scripts" / "version_check.py"
HOOK = REPO / "hooks" / "session-start.sh"

GIT_ENV = {
    "GIT_AUTHOR_NAME": "Test Author",
    "GIT_AUTHOR_EMAIL": "author@example.com",
    "GIT_COMMITTER_NAME": "Test Author",
    "GIT_COMMITTER_EMAIL": "author@example.com",
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_NOSYSTEM": "1",
}

UPDATE_CMD = "claude plugin marketplace update rumble && claude plugin update rumble@rumble"


def load_module():
    spec = importlib.util.spec_from_file_location("version_check", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def manifest(version, name="rumble"):
    return json.dumps({"name": name, "version": version})


class VersionCheckTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.env = {**os.environ, **GIT_ENV}
        self.env.pop("CLAUDE_PROJECT_DIR", None)
        self.plugin = self.tmp / "plugin"
        (self.plugin / ".claude-plugin").mkdir(parents=True)
        self.env["CLAUDE_PLUGIN_ROOT"] = str(self.plugin)
        self.project = self.tmp / "project"

    def tearDown(self):
        subprocess.run(["rm", "-rf", str(self.tmp)], check=True)

    def git(self, cwd, *args):
        subprocess.run(["git", *args], cwd=cwd, env=self.env, check=True,
                       capture_output=True)

    def installed(self, text):
        (self.plugin / ".claude-plugin" / "plugin.json").write_text(text)

    def origin_with(self, text, path=".claude-plugin/plugin.json"):
        """Bare origin whose main has `text` at `path`, cloned to self.project."""
        work = self.tmp / "work"
        work.mkdir()
        self.git(work, "init", "-q", "-b", "main")
        (work / path).parent.mkdir(parents=True, exist_ok=True)
        (work / path).write_text(text)
        self.git(work, "add", "-A")
        self.git(work, "commit", "-q", "-m", "init")
        origin = self.tmp / "origin.git"
        self.git(self.tmp, "clone", "-q", "--bare", str(work), str(origin))
        self.git(self.tmp, "clone", "-q", str(origin), str(self.project))

    def run_script(self):
        r = subprocess.run(["python3", str(SCRIPT), str(self.project)],
                           env=self.env, capture_output=True, text=True, timeout=10)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stderr, "")
        return r.stdout

    def assert_silent(self):
        self.assertEqual(self.run_script(), "")

    # -- warn --------------------------------------------------------------

    def test_warns_when_installed_is_older(self):
        self.installed(manifest("0.8.0"))
        self.origin_with(manifest("0.8.1"))
        out = self.run_script()
        self.assertEqual(len(out.splitlines()), 1, out)
        self.assertIn("(0.8.0)", out)
        self.assertIn("(0.8.1)", out)
        self.assertIn("origin/main", out)
        self.assertIn(UPDATE_CMD, out)
        self.assertIn("restart", out)

    def test_warns_on_multi_digit_parts(self):
        self.installed(manifest("0.9.0"))
        self.origin_with(manifest("0.10.0"))
        self.assertIn(UPDATE_CMD, self.run_script())

    # -- silent ------------------------------------------------------------

    def test_silent_when_equal(self):
        self.installed(manifest("0.8.1"))
        self.origin_with(manifest("0.8.1"))
        self.assert_silent()

    def test_silent_when_installed_is_newer(self):
        self.installed(manifest("0.10.0"))
        self.origin_with(manifest("0.9.9"))
        self.assert_silent()

    def test_silent_in_a_non_rumble_repo(self):
        self.installed(manifest("0.8.0"))
        self.origin_with(manifest("9.0.0", name="other"))
        self.assert_silent()

    def test_silent_when_origin_main_has_no_manifest(self):
        self.installed(manifest("0.8.0"))
        self.origin_with("x", path="README.md")
        self.assert_silent()

    def test_silent_without_origin_main(self):
        self.installed(manifest("0.8.0"))
        self.project.mkdir()
        self.git(self.project, "init", "-q", "-b", "main")
        self.assert_silent()

    def test_silent_outside_a_git_repo(self):
        self.installed(manifest("0.8.0"))
        self.project.mkdir()
        self.env["GIT_CEILING_DIRECTORIES"] = str(self.tmp)
        self.assert_silent()

    def test_silent_when_plugin_root_unset(self):
        self.origin_with(manifest("0.8.1"))
        del self.env["CLAUDE_PLUGIN_ROOT"]
        self.assert_silent()

    def test_silent_when_installed_manifest_missing(self):
        self.origin_with(manifest("0.8.1"))
        self.assert_silent()

    def test_silent_when_installed_manifest_malformed(self):
        self.installed("{not json")
        self.origin_with(manifest("0.8.1"))
        self.assert_silent()

    def test_silent_when_origin_manifest_malformed(self):
        self.installed(manifest("0.8.0"))
        self.origin_with("{not json")
        self.assert_silent()

    def test_silent_when_origin_manifest_is_not_an_object(self):
        self.installed(manifest("0.8.0"))
        self.origin_with("[1, 2]")
        self.assert_silent()

    def test_silent_when_installed_version_malformed(self):
        self.installed(manifest("0.8"))
        self.origin_with(manifest("0.8.1"))
        self.assert_silent()

    def test_silent_when_origin_version_malformed(self):
        self.installed(manifest("0.8.0"))
        self.origin_with(manifest("next"))
        self.assert_silent()

    # -- the hook ----------------------------------------------------------

    def run_hook(self):
        self.env["CLAUDE_PROJECT_DIR"] = str(self.project)
        # The hook finds the script relative to itself, not via the plugin root.
        r = subprocess.run(["/bin/sh", str(HOOK)], env=self.env, capture_output=True,
                           text=True, timeout=10)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def test_hook_warns_without_rumble_config(self):
        self.installed(manifest("0.8.0"))
        self.origin_with(manifest("0.8.1"))
        out = self.run_hook()
        self.assertIn(UPDATE_CMD, out)
        self.assertNotIn("Rumble is active", out)

    def test_hook_keeps_active_message_with_config(self):
        self.installed(manifest("0.8.1"))
        self.origin_with(manifest("0.8.1"))
        (self.project / ".claude").mkdir()
        (self.project / ".claude" / "rumble.md").write_text("# cfg\n")
        out = self.run_hook()
        self.assertTrue(out.startswith("Rumble is active in this repo"), out)
        self.assertNotIn(UPDATE_CMD, out)

    def test_hook_survives_without_python3(self):
        self.installed(manifest("0.8.0"))
        self.origin_with(manifest("0.8.1"))
        bindir = self.tmp / "bin"
        bindir.mkdir()
        for tool in ("git", "dirname"):
            path = subprocess.run(["sh", "-c", f"command -v {tool}"], capture_output=True,
                                  text=True, check=True).stdout.strip()
            (bindir / tool).symlink_to(path)
        self.env["PATH"] = str(bindir)
        self.assertEqual(self.run_hook(), "")


class NewerTest(unittest.TestCase):
    def setUp(self):
        self.newer = load_module().newer

    def test_compares_numerically(self):
        self.assertTrue(self.newer("0.10.0", "0.9.0"))
        self.assertFalse(self.newer("0.9.0", "0.10.0"))
        self.assertTrue(self.newer("1.0.0", "0.99.99"))
        self.assertTrue(self.newer("0.8.10", "0.8.9"))

    def test_equal_is_not_newer(self):
        self.assertFalse(self.newer("0.8.1", "0.8.1"))


if __name__ == "__main__":
    unittest.main()
