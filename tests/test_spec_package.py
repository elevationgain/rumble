"""Tests for scripts/spec_package.py.

Each test copies the members package into a temp dir, changes one thing, and
runs the script on it.
"""

import contextlib
import copy
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "spec_package.py"
MEMBERS = ROOT / "tests" / "fixtures" / "members"
CONTRACT_DOC = ROOT / "docs" / "package-contract.md"
MANIFEST = "build-package.json"


class SpecPackageTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.reset()

    def tearDown(self):
        self._tmp.cleanup()

    def reset(self):
        """Start again from an unchanged members package."""
        self.pkg = self.tmp / "members"
        shutil.rmtree(self.pkg, ignore_errors=True)
        shutil.copytree(MEMBERS, self.pkg)
        self.m = json.loads((self.pkg / MANIFEST).read_text())
        self.component = self.m["components"][0]
        self.decision = self.m["decisions"][0]
        self.audit, self.remove = self.m["slices"]
        self.question = self.m["questions"][0]

    def save(self):
        (self.pkg / MANIFEST).write_text(json.dumps(self.m))

    def add_slice(self, ident, depends_on=(), uses=()):
        s = copy.deepcopy(self.audit)
        s.update(id=ident, depends_on=list(depends_on), uses=list(uses))
        s["outcomes"][0]["id"] = f"{ident}-outcome"
        self.m["slices"].append(s)
        return s

    def run_script(self, *args, script=SCRIPT, cwd=None):
        return subprocess.run(
            [sys.executable, str(script), *map(str, args)], cwd=cwd or self.tmp,
            capture_output=True, text=True,
        )

    def check(self, *args, code=0):
        """Run check --json on the package as it is on disk."""
        r = self.run_script("check", self.pkg, "--json", *args)
        self.assertEqual(r.returncode, code, r.stdout + r.stderr)
        self.assertEqual(r.stderr, "")
        return json.loads(r.stdout)

    def fails(self, *expected, save=True):
        """The errors are exactly `expected`, each (rule, id); returns them."""
        if save:
            self.save()
        out = self.check(code=1)
        self.assertEqual([(e["rule"], e["id"]) for e in out["errors"]], list(expected),
                         out["errors"])
        self.assertIs(out["ok"], False)
        self.assertEqual(out["slices"], [])
        return out["errors"]

    def unreadable(self, *args):
        r = self.run_script("check", *args)
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertEqual(r.stdout, "")
        self.assertNotIn("Traceback", r.stderr)
        self.assertTrue(r.stderr.strip())
        return r.stderr

    # --- the example -----------------------------------------------------------

    def test_example_passes(self):
        r = self.run_script("check", MEMBERS)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(r.stdout.splitlines(),
                         ["ready audit-foundation", "ready remove-member"])

    def test_example_json(self):
        self.assertEqual(self.check(), {
            "contract": 1,
            "package": {"id": "members", "version": "2026-12-22.1"},
            "ok": True,
            "errors": [],
            "warnings": [],
            "slices": [
                {"id": "audit-foundation", "state": "ready", "reasons": []},
                {"id": "remove-member", "state": "ready", "reasons": []},
            ],
        })

    def test_doc_example_is_the_fixture(self):
        blocks = re.findall(r"```json\n(.*?)```", CONTRACT_DOC.read_text(), re.S)
        self.assertIn((MEMBERS / MANIFEST).read_text(), blocks)

    def test_doc_names_every_rule(self):
        doc = CONTRACT_DOC.read_text()
        for rule in ("unsupported-contract", "missing-field", "unknown-field", "bad-value",
                     "duplicate-id", "unknown-reference", "missing-file", "empty-file",
                     "outside-package", "invalid-json", "dependency-cycle",
                     "missing-dependency", "no-outcomes", "large-doc", "many-outcomes"):
            self.assertIn(f"`{rule}`", doc)

    def test_runs_from_a_copy_outside_the_repo(self):
        with tempfile.TemporaryDirectory() as elsewhere:
            script = shutil.copy(SCRIPT, elsewhere)
            r = self.run_script("check", self.pkg, script=script, cwd=elsewhere)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn("ready remove-member", r.stdout)
            self.assertEqual(os.listdir(elsewhere), ["spec_package.py"])

    # --- fields and values -----------------------------------------------------

    def test_unsupported_contract_is_the_only_problem(self):
        for value in (2, 0, True, 1.0, "1", None):
            with self.subTest(value=value):
                self.reset()
                self.m["contract"] = value
                self.m["surprise"] = 1
                del self.m["slices"]
                self.fails(("unsupported-contract", None))

    def test_missing_field(self):
        # Every key at every level, apart from `critical`.
        def places():
            return [(self.m, None), (self.m["package"], None),
                    (self.component, "audit-log"), (self.decision, "d-session-store"),
                    (self.remove, "remove-member"),
                    (self.remove["outcomes"][0], "removed-loses-access"),
                    (self.question, "q-removal-notice")]
        for n, (obj, ident) in enumerate(places()):
            for key in [k for k in obj if k != "critical"]:
                with self.subTest(entry=ident, place=n, key=key):
                    self.reset()
                    del places()[n][0][key]
                    # Without its own ID, an outcome is placed by its slice's.
                    expected = ident if key != "id" else (
                        "remove-member" if ident == "removed-loses-access" else None)
                    error, = self.fails(("missing-field", expected))
                    self.assertIn(key, error["message"])

    def test_critical_is_optional(self):
        del self.remove["critical"]
        self.save()
        self.check()

    def test_unknown_field(self):
        for name in ("m", "package", "component", "decision", "remove", "outcome", "question"):
            with self.subTest(place=name):
                self.reset()
                obj = {"package": self.m["package"],
                       "outcome": self.remove["outcomes"][0]}.get(name) or getattr(self, name)
                obj["estimate"] = 3
                error, = self.fails(("unknown-field",
                                     None if name in ("m", "package") else obj["id"]))
                self.assertIn("estimate", error["message"])

    def test_x_keys_are_ignored(self):
        for obj in (self.m, self.m["package"], self.component, self.decision, self.remove,
                    self.remove["outcomes"][0], self.question):
            obj["x-tool"] = {"id": 7, "nested": [None]}
        self.save()
        self.check()
        path = self.pkg / MANIFEST
        path.write_text(path.read_text().replace(
            '"x-tool"', '"x-a": 1, "x-a": {"b": 1, "b": 2}, "x-tool"'))
        self.check()

    def test_bad_value(self):
        o = "removed-loses-access"
        q = "q-removal-notice"
        cases = [
            (None, lambda: self.m.update(package="members")),
            (None, lambda: self.m["package"].update(id="Members")),
            (None, lambda: self.m["package"].update(version=3)),
            (None, lambda: self.m.update(components={})),
            (None, lambda: self.m.update(slices=None)),
            (None, lambda: self.m["decisions"].append("d-other")),
            ("audit-log", lambda: self.component.update(failure="")),
            ("audit-log", lambda: self.component.update(concurrency=" \n")),
            ("audit-log", lambda: self.component.update(owner=None)),
            ("audit-log", lambda: self.component.update(contract=["a"])),
            ("d-session-store", lambda: self.decision.update(doc="decisions\\session-store.md")),
            ("remove-member", lambda: self.remove.update(title=None)),
            ("remove-member", lambda: self.remove.update(critical=None)),
            ("remove-member", lambda: self.remove.update(critical=True)),
            ("remove-member", lambda: self.remove.update(outcomes=None)),
            ("remove-member", lambda: self.remove.update(uses="audit-log")),
            ("remove-member", lambda: self.remove.update(depends_on=None)),
            ("remove-member", lambda: self.remove.update(depends_on=[["audit-foundation"]])),
            ("remove-member", lambda: self.remove.update(depends_on=["audit-foundation"] * 2)),
            (o, lambda: self.remove["outcomes"][0].update(kind="should")),
            (o, lambda: self.remove["outcomes"][0].update(proof=[])),
            (q, lambda: self.question.update(kind="idea")),
            (q, lambda: self.question.update(default="")),
            (q, lambda: self.question.update(answer=False)),
            ("Remove_Member", lambda: self.remove.update(id="Remove_Member")),
            ("remove--member", lambda: self.remove.update(id="remove--member")),
            ("remove-member\n", lambda: self.remove.update(id="remove-member\n")),
            ("existing", lambda: self.decision.update(id="existing")),
        ]
        for n, (ident, change) in enumerate(cases):
            with self.subTest(case=n, ident=ident):
                self.reset()
                change()
                self.fails(("bad-value", ident))

    def test_a_package_needs_a_slice(self):
        # The component's owner and the question's blocks still name slices.
        self.m["slices"] = []
        error, = self.fails(("bad-value", None))
        self.assertIn("at least one slice", error["message"])

    def test_repeated_key_is_a_bad_value(self):
        path = self.pkg / MANIFEST
        good = path.read_text()
        for old, new, ident in (
            ('"contract": 1,', '"contract": 2, "contract": 1,', None),
            ('"critical":', '"critical": "x", "critical":', "remove-member"),
            ('"decisions": [\n', '"decisions": [], "decisions": [\n', None),
        ):
            with self.subTest(old=old):
                self.assertEqual(good.count(old), 1)
                path.write_text(good.replace(old, new))
                self.fails(("bad-value", ident), save=False)

    # --- IDs and references ----------------------------------------------------

    def test_duplicate_id(self):
        def twice():
            self.add_slice("audit-foundation")

        cases = [
            ("audit-log", lambda: self.decision.update(id="audit-log") or
             self.remove.update(decisions=["audit-log"])),
            ("remove-member", lambda: self.question.update(id="remove-member")),
            ("audit-recorded", lambda: self.remove["outcomes"][0].update(id="audit-recorded")),
            ("audit-foundation", twice),
        ]
        for ident, change in cases:
            with self.subTest(ident=ident):
                self.reset()
                change()
                self.fails(("duplicate-id", ident))

    def test_package_id_is_outside_the_namespace(self):
        self.m["package"]["id"] = "remove-member"
        self.save()
        self.check()

    def test_duplicate_slice_does_not_make_a_false_cycle(self):
        self.add_slice("audit-foundation", depends_on=["remove-member"])
        self.fails(("duplicate-id", "audit-foundation"))

    def test_unknown_reference(self):
        cases = [
            ("audit-log", lambda: self.component.update(owner="nobody")),
            ("remove-member", lambda: self.remove.update(depends_on=["nobody"])),
            ("remove-member", lambda: self.remove.update(uses=["nobody"])),
            ("remove-member", lambda: self.remove.update(decisions=["nobody"])),
            ("q-removal-notice", lambda: self.question.update(blocks=["nobody"])),
        ]
        for n, (ident, change) in enumerate(cases):
            with self.subTest(case=n):
                self.reset()
                change()
                error, = self.fails(("unknown-reference", ident))
                self.assertIn("nobody", error["message"])

    def test_reference_to_the_wrong_kind_of_entry(self):
        self.remove["uses"] = ["d-session-store"]
        self.fails(("unknown-reference", "remove-member"))

    def test_existing_is_only_an_owner(self):
        self.component["owner"] = "existing"
        self.remove["depends_on"] = []
        self.save()
        self.check()
        self.remove["depends_on"] = ["existing"]
        self.fails(("unknown-reference", "remove-member"))

    # --- files -----------------------------------------------------------------

    def test_missing_file(self):
        for path in ("slices/gone.md", "slices", ".", "slices/remove-member.md/",
                     "slices/\0.md", "slices/" + "x" * 5000):
            with self.subTest(path=path[:30]):
                self.reset()
                self.remove["doc"] = path
                self.fails(("missing-file", "remove-member"))

    def test_missing_component_and_decision_files(self):
        self.component["contract"] = "gone.json"
        self.decision["doc"] = "gone.md"
        self.fails(("missing-file", "audit-log"), ("missing-file", "d-session-store"))

    def test_empty_file(self):
        for path, ident in (("components/audit-log.schema.json", "audit-log"),
                            ("decisions/session-store.md", "d-session-store"),
                            ("slices/remove-member.md", "remove-member")):
            for text in ("", " \n\t\n"):
                with self.subTest(path=path, text=text):
                    self.reset()
                    (self.pkg / path).write_text(text)
                    self.fails(("empty-file", ident))

    def test_outside_package(self):
        (self.tmp / "outside.md").write_text("# Outside\n")
        (self.tmp / "members-2").mkdir(exist_ok=True)
        (self.tmp / "members-2" / "doc.md").write_text("# Next door\n")
        for path in ("../outside.md", "slices/../../outside.md", "../members-2/doc.md",
                     str(self.tmp / "outside.md"), str(self.pkg / "slices/remove-member.md")):
            with self.subTest(path=path):
                self.reset()
                self.remove["doc"] = path
                self.fails(("outside-package", "remove-member"))

    def test_path_that_leaves_the_package_and_comes_back(self):
        (self.pkg / "loop").symlink_to(".")
        for path in ("../members/slices/remove-member.md",
                     "slices/../../members/slices/remove-member.md",
                     "loop/../members/slices/remove-member.md"):
            with self.subTest(path=path):
                self.remove["doc"] = path
                self.fails(("outside-package", "remove-member"))

    def test_path_with_dots_that_stays_in_the_package(self):
        (self.pkg / "a" / "b").mkdir(parents=True)
        (self.pkg / "deep").symlink_to("a/b")
        for path in ("slices/../decisions/session-store.md",
                     "./slices/./remove-member.md",
                     "deep/../../slices/remove-member.md"):
            with self.subTest(path=path):
                self.remove["doc"] = path
                self.save()
                self.check()

    def test_symlink_out_of_the_package(self):
        (self.tmp / "outside.md").write_text("# Outside\n")
        doc = self.pkg / "slices" / "remove-member.md"
        doc.unlink()
        doc.symlink_to(self.tmp / "outside.md")
        self.fails(("outside-package", "remove-member"))

    def test_symlinked_directory_out_of_the_package(self):
        (self.pkg / "slices").rename(self.tmp / "slices")
        (self.pkg / "slices").symlink_to(self.tmp / "slices")
        self.fails(("outside-package", "audit-foundation"),
                   ("outside-package", "remove-member"))

    def test_symlink_inside_the_package(self):
        doc = self.pkg / "slices" / "remove-member.md"
        doc.rename(self.pkg / "real.md")
        doc.symlink_to("../real.md")
        self.check()

    def test_package_reached_through_a_symlink(self):
        link = self.tmp / "link"
        link.symlink_to(self.pkg)
        self.pkg = link
        self.check()

    def test_invalid_json(self):
        for text in (b'{"type": }', b"\xff{}", b'{"a": NaN}', b"[" * 200000):
            with self.subTest(text=text[:20]):
                (self.pkg / "components/audit-log.schema.json").write_bytes(text)
                self.fails(("invalid-json", "audit-log"))

    def test_only_json_contracts_are_parsed(self):
        (self.pkg / "components/audit-log.md").write_text("Not { JSON\n")
        self.component["contract"] = "components/audit-log.md"
        self.save()
        self.check()

    # --- the graph -------------------------------------------------------------

    def test_dependency_cycle(self):
        self.audit["depends_on"] = ["remove-member"]
        self.add_slice("outside-the-cycle", depends_on=["remove-member"])
        error, = self.fails(("dependency-cycle", "audit-foundation"))
        self.assertIn("audit-foundation, remove-member", error["message"])
        self.assertIn("audit-foundation -> remove-member", error["message"])
        self.assertIn("remove-member -> audit-foundation", error["message"])
        self.assertNotIn("outside-the-cycle", error["message"])

    def test_slice_depending_on_itself_is_a_cycle(self):
        self.audit["depends_on"] = ["audit-foundation"]
        error, = self.fails(("dependency-cycle", "audit-foundation"))
        self.assertIn("audit-foundation -> audit-foundation", error["message"])

    def test_two_cycles_are_two_errors(self):
        self.audit["depends_on"] = ["audit-foundation"]
        self.add_slice("a", depends_on=["b"])
        self.add_slice("b", depends_on=["a"])
        self.fails(("dependency-cycle", "audit-foundation"), ("dependency-cycle", "a"))

    def test_cycles_that_share_a_slice_are_one_error(self):
        self.audit["depends_on"] = ["remove-member", "list-members"]
        self.add_slice("list-members", depends_on=["audit-foundation"])
        error, = self.fails(("dependency-cycle", "audit-foundation"))
        self.assertIn("audit-foundation, remove-member, list-members", error["message"])
        for link in ("audit-foundation -> remove-member", "remove-member -> audit-foundation",
                     "audit-foundation -> list-members", "list-members -> audit-foundation"):
            self.assertIn(link, error["message"])

    def test_missing_dependency(self):
        self.remove["depends_on"] = []
        error, = self.fails(("missing-dependency", "remove-member"))
        self.assertIn("audit-log", error["message"])
        self.assertIn("audit-foundation", error["message"])

    def test_indirect_dependency_is_enough(self):
        self.add_slice("report", depends_on=["remove-member"], uses=["audit-log"])
        self.save()
        self.check()

    def test_slice_may_use_what_it_builds(self):
        self.audit["uses"] = ["audit-log"]
        self.save()
        self.check()

    def test_unknown_reference_further_down_hides_missing_dependency(self):
        self.add_slice("middle", depends_on=["nobody"])
        self.remove["depends_on"] = ["middle"]
        self.fails(("unknown-reference", "middle"))

    def test_no_outcomes(self):
        self.remove["outcomes"] = []
        self.fails(("no-outcomes", "remove-member"))

    # --- many problems, and odd input --------------------------------------------

    def test_every_error_is_reported_in_one_run(self):
        self.component["owner"] = "nobody"
        self.decision["doc"] = "gone.md"
        self.remove["surprise"] = 1
        self.remove["outcomes"] = []
        self.audit["depends_on"] = ["audit-foundation"]
        del self.question["text"]
        self.save()
        out = self.check(code=1)
        self.assertCountEqual([(e["rule"], e["id"]) for e in out["errors"]], [
            ("unknown-reference", "audit-log"), ("missing-file", "d-session-store"),
            ("unknown-field", "remove-member"), ("no-outcomes", "remove-member"),
            ("dependency-cycle", "audit-foundation"), ("missing-field", "q-removal-notice")])
        text = self.run_script("check", self.pkg)
        self.assertEqual(text.returncode, 1)
        for e in out["errors"]:
            self.assertIn(f"error {e['rule']} {e['id']}: {e['message']}", text.stdout)
        self.assertNotIn("ready", text.stdout)
        self.assertNotIn("blocked", text.stdout)

    def test_no_value_anywhere_crashes_it(self):
        spec = importlib.util.spec_from_file_location("spec_package", SCRIPT)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)

        def places(node, path=()):
            items = node.items() if isinstance(node, dict) else (
                enumerate(node) if isinstance(node, list) else ())
            for key, child in items:
                yield path + (key,)
                yield from places(child, path + (key,))

        good = copy.deepcopy(self.m)
        for path in places(good):
            for value in (None, 0, 1.5, True, "", "\ud800\n\u00e9", [], {}, [1, None, [], {}]):
                self.m = copy.deepcopy(good)
                node = self.m
                for key in path[:-1]:
                    node = node[key]
                node[path[-1]] = value
                self.save()
                for extra in ([], ["--json"]):
                    with self.subTest(path=path, value=value, extra=extra):
                        raw = io.BytesIO()
                        out = io.TextIOWrapper(raw, encoding="ascii")
                        with contextlib.redirect_stdout(out):
                            code = module.main(["check", str(self.pkg), *extra])
                            out.flush()
                        self.assertIn(code, (0, 1))
                        self.assertTrue(raw.getvalue())

    def test_exit_2_when_it_cannot_be_read(self):
        self.unreadable(self.tmp / "nowhere")
        self.unreadable(self.pkg / MANIFEST)
        for text in (b"", b"{", b"[]", b"1", b"\xff\xfe{}", b"[" * 200000,
                     b'{"contract": NaN}'):
            with self.subTest(text=text[:20]):
                (self.pkg / MANIFEST).write_bytes(text)
                self.unreadable(self.pkg)
                self.unreadable(self.pkg, "--json")
        (self.pkg / MANIFEST).unlink()
        self.assertIn(MANIFEST, self.unreadable(self.pkg))

    # --- slice states ------------------------------------------------------------

    def states(self, *args, code=0):
        return {s["id"]: (s["state"], s["reasons"])
                for s in self.check(*args, code=code)["slices"]}

    def test_blocked_slice_and_its_dependents_do_not_stop_the_rest(self):
        self.question["default"] = None
        self.add_slice("restore-member", depends_on=["remove-member"])
        self.add_slice("list-members")
        self.save()
        self.assertEqual(self.states(), {
            "audit-foundation": ("ready", []),
            "remove-member": ("blocked", [{"question": "q-removal-notice"}]),
            "restore-member": ("blocked", [{"slice": "remove-member"}]),
            "list-members": ("ready", []),
        })
        r = self.run_script("check", self.pkg)
        self.assertEqual(r.returncode, 0)
        self.assertEqual(r.stdout.splitlines(), [
            "ready audit-foundation",
            "blocked remove-member: question q-removal-notice",
            "blocked restore-member: slice remove-member",
            "ready list-members",
        ])

    def test_what_blocks(self):
        for kind in ("decision", "access"):
            for default, answer, state in ((None, None, "blocked"), ("No", None, "ready"),
                                           (None, "Yes", "ready"), ("No", "Yes", "ready")):
                with self.subTest(kind=kind, default=default, answer=answer):
                    self.question.update(kind=kind, default=default, answer=answer)
                    self.save()
                    self.assertEqual(self.states()["remove-member"][0], state)

    def test_slice_option_changes_only_the_exit_code(self):
        self.question["default"] = None
        self.save()
        full = self.check()
        self.assertEqual(self.check("--slice", "audit-foundation"), full)
        self.assertEqual(self.check("--slice", "remove-member", code=1), full)

    def test_unknown_slice_is_a_usage_error(self):
        self.assertIn("nobody", self.unreadable(self.pkg, "--slice", "nobody"))
        self.remove["outcomes"] = []
        self.save()
        self.assertEqual(self.check("--slice", "nobody", code=1)["errors"][0]["rule"],
                         "no-outcomes")

    def test_build_order(self):
        # Dependencies first, otherwise the manifest's order.
        self.m["slices"].reverse()
        self.add_slice("list-members")
        self.save()
        self.assertEqual(list(self.states()),
                         ["audit-foundation", "remove-member", "list-members"])

    # --- warnings ----------------------------------------------------------------

    def warnings(self):
        out = self.check()
        self.assertIs(out["ok"], True)
        return [(w["rule"], w["id"]) for w in out["warnings"]]

    def test_large_doc(self):
        doc = self.pkg / "slices" / "remove-member.md"
        doc.write_text("x" * 20 * 1024)
        self.assertEqual(self.warnings(), [])
        doc.write_text("x" * (20 * 1024 + 1))
        self.assertEqual(self.warnings(), [("large-doc", "remove-member")])
        self.check("--slice", "remove-member")
        r = self.run_script("check", self.pkg)
        self.assertIn("warning large-doc remove-member: ", r.stdout)
        self.assertIn("ready remove-member", r.stdout)

    def test_many_outcomes(self):
        first = self.remove["outcomes"][0]
        self.remove["outcomes"] = [dict(first, id=f"outcome-{n}") for n in range(8)]
        self.save()
        self.assertEqual(self.warnings(), [])
        self.remove["outcomes"].append(first)
        self.save()
        self.assertEqual(self.warnings(), [("many-outcomes", "remove-member")])


if __name__ == "__main__":
    unittest.main()
