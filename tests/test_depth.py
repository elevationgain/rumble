"""Tests for scripts/depth.py.

Each test runs the script in a throwaway directory built in a temp dir, with
the config at .claude/rumble.md under it.
"""

import json
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "depth.py"

HEAD = textwrap.dedent(
    """\
    # Rumble config

    ## Base branch

    main

    """
)

TAIL = textwrap.dedent(
    """\

    ## Never

    - touch production data
    """
)

DEFAULTS = {"profile": "standard", "critical_paths": [], "sample_rate": 0,
            "max_rounds": 4}


class DepthTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.config = self.root / ".claude" / "rumble.md"
        self.config.parent.mkdir(parents=True)
        self.config.write_text(HEAD + TAIL)

    def tearDown(self):
        self._tmp.cleanup()

    def settings_section(self, body):
        self.config.write_text(HEAD + "## Settings\n\n" + textwrap.dedent(body) + TAIL)

    def run_script(self, *args):
        return subprocess.run(
            [sys.executable, str(SCRIPT), *args], cwd=self.root,
            capture_output=True, text=True,
        )

    def settings(self):
        r = self.run_script("settings")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return json.loads(r.stdout)

    def bad_settings(self, body, *expected):
        self.settings_section(body)
        r = self.run_script("settings")
        self.assertEqual(r.returncode, 1, r.stdout)
        for text in expected:
            self.assertIn(text, r.stdout + r.stderr)
        return r

    def minimum(self, paths, *extra):
        (self.root / "paths.txt").write_text("".join(p + "\n" for p in paths))
        r = self.run_script("minimum", "--paths", "paths.txt", *extra)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return json.loads(r.stdout)

    # --- settings ------------------------------------------------------------

    def test_no_section_gives_defaults(self):
        self.assertEqual(self.settings(), DEFAULTS)

    def test_empty_section_gives_defaults(self):
        self.settings_section("")
        self.assertEqual(self.settings(), DEFAULTS)

    def test_full_section_with_comments(self):
        self.settings_section(
            """\
            profile: prototype          # the default depth and the floor
            critical_paths:             # prefixes that force `critical`
              - src/auth/
              - supabase/migrations/ <!-- from #12 -->
            sample_rate: 0.2
            max_rounds: 6
            """
        )
        self.assertEqual(self.settings(), {
            "profile": "prototype",
            "critical_paths": ["src/auth/", "supabase/migrations/"],
            "sample_rate": 0.2,
            "max_rounds": 6,
        })

    def test_partial_section_fills_defaults(self):
        self.settings_section("profile: critical\n")
        self.assertEqual(self.settings(), dict(DEFAULTS, profile="critical"))

    def test_inline_empty_list(self):
        self.settings_section("critical_paths: []\n")
        self.assertEqual(self.settings()["critical_paths"], [])

    def test_commented_out_section_is_ignored(self):
        self.config.write_text(
            HEAD + "<!--\n## Settings\n\nprofile: bogus\n-->\n" + TAIL)
        self.assertEqual(self.settings(), DEFAULTS)

    def test_template_example_is_off_until_uncommented(self):
        template = (SCRIPT.parent.parent / "templates" / "rumble.md").read_text()
        self.config.write_text(template)
        self.assertEqual(self.settings(), DEFAULTS)
        start = template.index("<!--\n## Settings")
        end = template.index("-->", start)
        self.config.write_text(template[:start] + template[start + 5:end]
                               + template[end + 3:])
        out = self.settings()
        self.assertEqual(out["profile"], "standard")
        self.assertTrue(out["critical_paths"])

    FULL = {"profile": "prototype", "critical_paths": ["src/auth/", "db/"],
            "sample_rate": 0.2, "max_rounds": 6}

    def test_whole_line_comment_before_first_key(self):
        self.settings_section(
            """\
            # internal dashboard, so prototype
            profile: prototype
            critical_paths:
              - src/auth/
              - db/
            sample_rate: 0.2
            max_rounds: 6
            """
        )
        self.assertEqual(self.settings(), self.FULL)

    def test_whole_line_comment_between_keys(self):
        self.settings_section(
            """\
            profile: prototype
            # auth and migrations are never light
            critical_paths:
              - src/auth/
              - db/
            sample_rate: 0.2
            max_rounds: 6
            """
        )
        self.assertEqual(self.settings(), self.FULL)

    def test_whole_line_comment_between_list_items(self):
        self.settings_section(
            """\
            profile: prototype
            critical_paths:
              - src/auth/
            # migrations too
              - db/
            sample_rate: 0.2
            max_rounds: 6
            """
        )
        self.assertEqual(self.settings(), self.FULL)

    def test_whole_line_comment_after_last_item(self):
        self.settings_section(
            """\
            profile: prototype
            critical_paths:
              - src/auth/
              - db/
            # end of critical paths
            sample_rate: 0.2
            max_rounds: 6
            # end of settings
            """
        )
        self.assertEqual(self.settings(), self.FULL)

    def test_bare_hash_line_is_a_comment(self):
        self.settings_section("profile: prototype\n#\nmax_rounds: 6\n")
        self.assertEqual(self.settings(),
                         dict(DEFAULTS, profile="prototype", max_rounds=6))

    def test_next_h2_heading_ends_section(self):
        self.settings_section("profile: prototype\n\n## Next\n\nmax_rounds: 6\n")
        self.assertEqual(self.settings(), dict(DEFAULTS, profile="prototype"))

    def test_h3_heading_ends_section(self):
        self.settings_section("profile: prototype\n\n### Sub\n\nmax_rounds: 6\n")
        self.assertEqual(self.settings(), dict(DEFAULTS, profile="prototype"))

    def test_sample_rate_bounds_accepted(self):
        for rate in ("0", "1", "1.0"):
            with self.subTest(rate=rate):
                self.settings_section(f"sample_rate: {rate}\n")
                self.assertEqual(self.settings()["sample_rate"], float(rate))

    def test_unknown_key_stops(self):
        self.bad_settings("profile: standard\nmax_round: 3\n", "max_round")

    def test_bad_profile_stops(self):
        self.bad_settings("profile: fast\n", "profile", "fast")

    def test_bad_sample_rates_stop(self):
        for rate in ("1.5", "-0.1", "lots", "nan", ""):
            with self.subTest(rate=rate):
                self.bad_settings(f"sample_rate: {rate}\n", "sample_rate")

    def test_bad_max_rounds_stop(self):
        for value in ("0", "-1", "2.5", "four", ""):
            with self.subTest(value=value):
                self.bad_settings(f"max_rounds: {value}\n", "max_rounds")

    def test_duplicate_key_stops(self):
        self.bad_settings("profile: standard\nprofile: critical\n", "profile")

    def test_list_item_without_key_stops(self):
        self.bad_settings("- src/auth/\n", "src/auth/")

    def test_list_item_under_scalar_key_stops(self):
        self.bad_settings("profile: standard\n  - src/auth/\n", "src/auth/")

    def test_empty_critical_path_stops(self):
        for item in ("-", "- /", "- ./"):
            with self.subTest(item=item):
                self.bad_settings(f"critical_paths:\n  {item}\n", "critical_paths")

    def test_critical_paths_scalar_stops(self):
        self.bad_settings("critical_paths: src/auth/\n", "critical_paths")

    def test_stray_line_stops(self):
        self.bad_settings("Some prose here.\n", "Some prose here.")

    def test_every_problem_is_named(self):
        r = self.bad_settings("profile: fast\nmax_rounds: 0\ncolour: red\n",
                              "profile", "max_rounds", "colour")
        self.assertEqual(r.stdout, "")

    # --- minimum -------------------------------------------------------------

    def test_minimum_defaults_to_standard(self):
        out = self.minimum(["src/app.py"])
        self.assertEqual(out["minimum"], "standard")
        self.assertTrue(any("profile" in r for r in out["reasons"]))

    def test_minimum_follows_profile(self):
        for profile, depth in (("prototype", "light"), ("standard", "standard"),
                               ("critical", "critical")):
            with self.subTest(profile=profile):
                self.settings_section(f"profile: {profile}\n")
                self.assertEqual(self.minimum(["src/app.py"])["minimum"], depth)

    def test_critical_path_forces_critical(self):
        self.settings_section("profile: prototype\ncritical_paths:\n  - src/auth/\n")
        out = self.minimum(["README.md", "src/auth/login.py"])
        self.assertEqual(out["minimum"], "critical")
        self.assertTrue(any("src/auth/login.py" in r and "src/auth/" in r
                            for r in out["reasons"]))

    def test_critical_prefix_does_not_match_sibling(self):
        for prefix in ("src/auth/", "src/auth"):
            with self.subTest(prefix=prefix):
                self.settings_section(
                    f"profile: prototype\ncritical_paths:\n  - {prefix}\n")
                self.assertEqual(self.minimum(["src/authz/roles.py",
                                               "src/auth.py"])["minimum"], "light")

    def test_critical_prefix_without_slash_matches_directory(self):
        self.settings_section("profile: prototype\ncritical_paths:\n  - src/auth\n")
        self.assertEqual(self.minimum(["src/auth/login.py"])["minimum"], "critical")

    def test_critical_prefix_matches_exact_file(self):
        self.settings_section(
            "profile: prototype\ncritical_paths:\n  - supabase/schema.sql\n")
        self.assertEqual(self.minimum(["supabase/schema.sql"])["minimum"], "critical")

    def test_dot_slash_paths_are_normalised(self):
        self.settings_section("profile: prototype\ncritical_paths:\n  - ./src/auth/\n")
        self.assertEqual(self.minimum(["./src/auth/login.py"])["minimum"], "critical")

    def test_never_raises_light_to_standard(self):
        self.settings_section("profile: prototype\n")
        out = self.minimum(["src/app.py"], "--never")
        self.assertEqual(out["minimum"], "standard")
        self.assertTrue(any("never" in r for r in out["reasons"]))

    def test_never_does_not_lower_critical(self):
        self.settings_section("profile: critical\n")
        self.assertEqual(self.minimum(["src/app.py"], "--never")["minimum"], "critical")

    def test_no_never_flag_keeps_light(self):
        self.settings_section("profile: prototype\n")
        self.assertEqual(self.minimum(["src/app.py"])["minimum"], "light")

    def test_empty_paths_file(self):
        self.settings_section("profile: prototype\ncritical_paths:\n  - src/auth/\n")
        self.assertEqual(self.minimum([])["minimum"], "light")

    def test_minimum_stops_on_bad_settings(self):
        self.settings_section("profile: fast\n")
        (self.root / "paths.txt").write_text("src/app.py\n")
        r = self.run_script("minimum", "--paths", "paths.txt")
        self.assertEqual(r.returncode, 1)
        self.assertIn("fast", r.stdout + r.stderr)

    # --- resolve -------------------------------------------------------------

    def test_resolve_takes_the_higher(self):
        depths = ["light", "standard", "critical"]
        for i, minimum in enumerate(depths):
            for j, proposed in enumerate(depths):
                with self.subTest(minimum=minimum, proposed=proposed):
                    r = self.run_script("resolve", "--minimum", minimum,
                                        "--proposed", proposed)
                    self.assertEqual(r.returncode, 0, r.stderr)
                    self.assertEqual(r.stdout.strip(), depths[max(i, j)])

    def test_resolve_rejects_unknown_depth(self):
        r = self.run_script("resolve", "--minimum", "standard", "--proposed", "none")
        self.assertNotEqual(r.returncode, 0)

    # --- sample --------------------------------------------------------------

    def sample(self, rate, seed):
        r = self.run_script("sample", "--rate", rate, "--seed", seed)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(r.stdout.strip(), ("yes", "no"))
        return r.stdout.strip()

    def test_sample_rate_zero_never_selects(self):
        self.assertEqual({self.sample("0", f"run-{i}") for i in range(50)}, {"no"})

    def test_sample_rate_one_always_selects(self):
        self.assertEqual({self.sample("1", f"run-{i}") for i in range(50)}, {"yes"})

    def test_sample_is_deterministic(self):
        for i in range(10):
            seed = f"2026-11-20-feat-x-{i}"
            self.assertEqual(self.sample("0.5", seed), self.sample("0.5", seed))

    def test_sample_mid_rate_selects_some(self):
        self.assertEqual({self.sample("0.5", f"run-{i}") for i in range(50)},
                         {"yes", "no"})

    def test_sample_rejects_bad_rate(self):
        for rate in ("1.5", "-0.1", "half"):
            with self.subTest(rate=rate):
                r = self.run_script("sample", "--rate", rate, "--seed", "x")
                self.assertNotEqual(r.returncode, 0)


if __name__ == "__main__":
    unittest.main()
