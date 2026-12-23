#!/usr/bin/env python3
"""Checks a build package: a directory with build-package.json at its root,
plus the files the manifest points to.

Usage:
  spec_package.py check DIR [--slice ID] [--json]

- check: prints every problem, one per line, as `error RULE ID: message` or
  `warning RULE ID: message` (`-` when no entry has the problem). Without
  errors, the slices follow in build order, as `ready ID` or
  `blocked ID: question ID, slice ID`. --json prints the same as one object.
  Exit 0 with no errors, 1 with errors, 2 when the package can't be read.
  With --slice, also exit 1 when that slice is blocked, and 2 when the
  package has no such slice.

The fields and rules are in Rumble's docs/package-contract.md. This file
stands alone: copy it anywhere and run it. It calls no model and no network.

Standard library only.
"""

import argparse
import json
import os
import re
import sys
from pathlib import Path

# First guesses. Going over either is a warning, never an error.
MAX_DOC_BYTES = 20 * 1024
MAX_OUTCOMES = 8

CONTRACT = 1
MANIFEST = "build-package.json"
EXISTING = "existing"
ID = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")

# What each field holds. A tuple lists the allowed values; "text?" may be null.
FIELDS = {
    "manifest": {"contract": "contract", "package": "object", "components": "list",
                 "decisions": "list", "slices": "list", "questions": "list"},
    "package": {"id": "id", "version": "text"},
    "component": {"id": "id", "title": "text", "owner": "ref", "contract": "file",
                  "failure": "text", "concurrency": "text"},
    "decision": {"id": "id", "title": "text", "doc": "file"},
    "slice": {"id": "id", "title": "text", "doc": "file", "depends_on": "refs",
              "uses": "refs", "decisions": "refs", "critical": "text",
              "outcomes": "list"},
    "outcome": {"id": "id", "kind": ("does", "never"), "statement": "text",
                "proof": ("local", "integration", "deployed", "evaluation")},
    "question": {"id": "id", "kind": ("decision", "access"), "text": "text",
                 "owner": "text", "blocks": "refs", "default": "text?",
                 "answer": "text?"},
}
OPTIONAL = {"critical"}
EXPECTED = {"object": "an object", "list": "a list", "text": "non-empty text",
            "text?": "non-empty text or null", "ref": "an ID", "refs": "a list of IDs",
            "file": "a path"}


class Unreadable(Exception):
    pass


class Object(dict):
    """A JSON object that remembers which keys it had more than once."""

    def __init__(self, pairs):
        super().__init__()
        self.repeated = set()
        for key, value in pairs:
            if key in self:
                self.repeated.add(key)
            self[key] = value


def not_json(name):
    raise ValueError(f"{name} is not JSON")


def parse(data):
    """Strict JSON from UTF-8 bytes, or ValueError."""
    try:
        return json.loads(data.decode("utf-8"), object_pairs_hook=Object,
                          parse_constant=not_json)
    except RecursionError:
        raise ValueError("nested too deeply") from None


def show(value):
    """A value from the package, safe to print on one line."""
    if isinstance(value, dict):
        return "an object"
    if isinstance(value, list):
        return "a list"
    return json.dumps(value)


def name(ident):
    """An ID as it is, or escaped when it's malformed; `-` for none."""
    if ident is None:
        return "-"
    return ident if ID.fullmatch(ident) else show(ident)


def is_text(value):
    return isinstance(value, str) and value.strip() != ""


def load(directory):
    path = Path(directory) / MANIFEST
    try:
        manifest = parse(path.read_bytes())
    except OSError as e:
        raise Unreadable(f"{path}: {e.strerror}")
    except ValueError as e:
        raise Unreadable(f"{path}: {e}")
    if not isinstance(manifest, dict):
        raise Unreadable(f"{path}: not a JSON object")
    return manifest


class Checker:
    def __init__(self, directory, manifest):
        self.root = Path(os.path.realpath(directory))
        self.manifest = manifest
        self.package = None
        self.errors = []
        self.warnings = []

    def error(self, rule, ident, message):
        self.errors.append({"rule": rule, "id": ident, "message": message})

    def warn(self, rule, ident, message):
        self.warnings.append({"rule": rule, "id": ident, "message": message})

    def run(self):
        m = self.manifest
        if "contract" in m and "contract" not in m.repeated and not (
                type(m["contract"]) is int and m["contract"] == CONTRACT):
            self.error("unsupported-contract", None,
                       f"contract: this checker supports {CONTRACT}, "
                       f"not {show(m['contract'])}")
            return
        top = self.fields("manifest", m, "", None)
        if "package" in top:
            package = self.fields("package", top["package"], "package.", None)
            if len(package) == 2 and ID.fullmatch(package["id"]):
                self.package = package
        self.components = self.entries("component", top, "components", "", None)
        self.decisions = self.entries("decision", top, "decisions", "", None)
        if top.get("slices") == []:
            self.error("bad-value", None, "slices: a package needs at least one slice")
            del top["slices"]  # so references to slices aren't reported too
        self.slices = self.entries("slice", top, "slices", "", None)
        for s in self.slices:
            self.read_outcomes(s)
        self.questions = self.entries("question", top, "questions", "", None)
        self.check_ids()
        self.check_references(top)
        self.check_graph()

    # --- fields ----------------------------------------------------------------

    def entries(self, kind, holder, key, where, ident):
        """Check each entry of a list; return the usable part of each. An
        entry that isn't an object is returned as an empty one."""
        found = []
        for n, value in enumerate(holder.get(key, [])):
            place = f"{where}{key}[{n}]"
            if isinstance(value, dict):
                entry = self.fields(kind, value, place + ".", ident)
            else:
                self.error("bad-value", ident,
                           f"{place}: expected an object, got {show(value)}")
                entry = {}
            entry["where"] = place
            found.append(entry)
        return found

    def fields(self, kind, value, where, ident):
        """Check one object's keys; return the fields that can be used."""
        named = "id" in FIELDS[kind] and kind != "package"
        if named and is_text(value.get("id")) and "id" not in value.repeated:
            ident = value["id"]
        for key in value:
            if key not in FIELDS[kind] and not key.startswith("x-"):
                self.error("unknown-field", ident, f"{where}{show(key)}: unknown field")
        usable = {}
        for key, holds in FIELDS[kind].items():
            place = where + key
            if key not in value:
                if key not in OPTIONAL:
                    self.error("missing-field", ident, f"{place}: missing")
            elif key in value.repeated:
                self.error("bad-value", ident, f"{place}: given more than once")
            elif self.good(value[key], holds, place, ident):
                usable[key] = value[key]
                if holds == "refs":
                    usable[key] = self.read_list(value[key], place, ident)
                elif holds == "file":
                    self.check_file(kind, value[key], place, ident)
        return usable

    def good(self, value, holds, place, ident):
        """Whether a value can be used. An ID in the wrong format can: other
        entries may still refer to it."""
        if isinstance(holds, tuple):
            ok, expected = isinstance(value, str) and value in holds, "one of " + ", ".join(holds)
        elif holds == "contract":
            return True
        elif holds == "id":
            if not (isinstance(value, str) and ID.fullmatch(value)):
                self.error("bad-value", ident,
                           f"{place}: expected a lowercase-hyphen ID, got {show(value)}")
            elif value == EXISTING and place != "package.id":
                self.error("bad-value", ident, f"{place}: {show(EXISTING)} is reserved")
            return is_text(value)
        else:
            expected = EXPECTED[holds]
            if holds == "object":
                ok = isinstance(value, dict)
            elif holds in ("list", "refs"):
                ok = isinstance(value, list)
            else:
                ok = is_text(value) or (holds == "text?" and value is None)
        if not ok:
            self.error("bad-value", ident, f"{place}: expected {expected}, got {show(value)}")
        return ok

    def read_list(self, values, place, ident):
        """The IDs in a reference list, each once, with None for any item
        that isn't one."""
        items = {}
        for value in values:
            if not is_text(value):
                self.error("bad-value", ident, f"{place}: expected an ID, got {show(value)}")
                value = None
            elif value in items:
                self.error("bad-value", ident, f"{place}: {show(value)} is listed again")
            items[value] = True
        return list(items)

    def read_outcomes(self, s):
        ident = s.get("id")
        if s.get("outcomes") == []:
            self.error("no-outcomes", ident, f"{s['where']}.outcomes: a slice needs at least one")
        if len(s.get("outcomes", [])) > MAX_OUTCOMES:
            self.warn("many-outcomes", ident,
                      f"{s['where']}.outcomes: {len(s['outcomes'])}, over {MAX_OUTCOMES}")
        s["outcomes"] = self.entries("outcome", s, "outcomes", s["where"] + ".", ident)

    # --- files -----------------------------------------------------------------

    def leaves(self, path):
        """Whether following a path goes outside the package at any step, even
        if it comes back: `../NAME/x` breaks once the directory is renamed."""
        at = self.root
        for part in path.split("/"):
            at = Path(os.path.realpath(at / part))
            if at != self.root and self.root not in at.parents:
                return True
        return False

    def check_file(self, kind, path, place, ident):
        if "\\" in path:
            self.error("bad-value", ident, f"{place}: use / in {show(path)}")
            return
        # Joined as text, so a trailing slash on a file still counts as missing.
        full = os.path.join(self.root, path)
        try:
            if os.path.isabs(path) or self.leaves(path):
                self.error("outside-package", ident,
                           f"{place}: {show(path)} is outside the package")
                return
            if not os.path.isfile(full):
                self.error("missing-file", ident, f"{place}: no file at {show(path)}")
                return
            data = Path(full).read_bytes()
        except (OSError, ValueError):
            self.error("missing-file", ident, f"{place}: can't read {show(path)}")
            return
        if not data.decode("utf-8-sig", errors="replace").strip():
            self.error("empty-file", ident, f"{place}: {show(path)} is empty")
        elif kind == "component" and path.lower().endswith(".json"):
            try:
                parse(data)
            except ValueError as e:
                self.error("invalid-json", ident, f"{place}: {show(path)}: {e}")
        elif kind == "slice" and len(data) > MAX_DOC_BYTES:
            self.warn("large-doc", ident,
                      f"{place}: {show(path)} is {len(data)} bytes, over {MAX_DOC_BYTES}")

    # --- IDs and references ----------------------------------------------------

    def check_ids(self):
        outcomes = [o for s in self.slices for o in s["outcomes"]]
        first = {}
        for entry in [*self.components, *self.decisions, *self.slices, *outcomes,
                      *self.questions]:
            ident = entry.get("id")
            if ident in first:
                self.error("duplicate-id", ident,
                           f"{entry['where']}.id: already the ID of {first[ident]}")
            elif ident is not None:
                first[ident] = entry["where"]

    def check_references(self, top):
        def check(target, entries, entry, key, value):
            """Report a reference to nothing, unless an entry of that kind has
            no usable ID: then that's the problem, and it's reported."""
            if value is None or value in {e.get("id") for e in entries}:
                return
            if target + "s" in top and all(
                    ID.fullmatch(e.get("id", "")) and e["id"] != EXISTING for e in entries):
                self.error("unknown-reference", entry.get("id"),
                           f"{entry['where']}.{key}: no {target} {show(value)}")

        for c in self.components:
            if c.get("owner") != EXISTING:
                check("slice", self.slices, c, "owner", c.get("owner"))
        for s in self.slices:
            for key, target, entries in (("depends_on", "slice", self.slices),
                                         ("uses", "component", self.components),
                                         ("decisions", "decision", self.decisions)):
                for value in s.get(key, []):
                    check(target, entries, s, key, value)
        for q in self.questions:
            for value in q.get("blocks", []):
                check("slice", self.slices, q, "blocks", value)

    # --- the graph -------------------------------------------------------------

    def check_graph(self):
        ids = [s.get("id") for s in self.slices]
        # Slices whose dependencies aren't certain, because of a problem that's
        # already reported. Nothing is concluded from what they don't reach.
        unsure = {s.get("id") for s in self.slices
                  if ids.count(s.get("id")) > 1 or "depends_on" not in s
                  or not set(s["depends_on"]) <= set(ids) - {None}}
        links = {s["id"]: [d for d in s.get("depends_on", []) if d in ids]
                 for s in self.slices if "id" in s and ids.count(s["id"]) == 1}

        def reach(start):
            """Every slice that can be reached from these, them included."""
            seen, queue = set(), list(start)
            while queue:
                ident = queue.pop()
                if ident is not None and ident not in seen:
                    seen.add(ident)
                    queue.extend(links.get(ident, []))
            return seen

        below = {ident: reach(links[ident]) for ident in links}
        reported = set()
        for ident in links:
            if ident not in below[ident] or ident in reported:
                continue
            members = [i for i in links if i in below[ident] and ident in below[i]]
            reported.update(members)
            chain = [f"{name(a)} -> {name(b)}" for a in members for b in links[a] if b in members]
            self.error("dependency-cycle", ident,
                       f"{', '.join(map(name, members))}: {', '.join(chain)}")

        components = [c.get("id") for c in self.components]
        owners = {c["id"]: c.get("owner") for c in self.components
                  if "id" in c and components.count(c["id"]) == 1}
        for s in self.slices:
            reached = reach(s.get("depends_on", [])) | {s.get("id")}
            if reached & unsure:
                continue
            for used in s.get("uses", []):
                owner = owners.get(used)
                if owner is not None and owner in ids and owner not in reached:
                    self.error("missing-dependency", s.get("id"),
                               f"{s['where']}.uses: {name(used)} is built by {name(owner)}, "
                               f"which this slice doesn't depend on")

    def states(self):
        """The slices in build order. Only for a package without errors."""
        waiting = {s["id"]: s for s in self.slices}
        done = {}
        while waiting:
            s = next(s for s in waiting.values()
                     if not any(d in waiting for d in s["depends_on"]))
            del waiting[s["id"]]
            reasons = [{"question": q["id"]} for q in self.questions
                       if s["id"] in q["blocks"] and q["answer"] is None
                       and q["default"] is None]
            reasons += [{"slice": d} for d in s["depends_on"]
                        if done[d]["state"] == "blocked"]
            done[s["id"]] = {"id": s["id"], "state": "blocked" if reasons else "ready",
                             "reasons": reasons}
        return list(done.values())


def print_text(result):
    for level in ("error", "warning"):
        for p in result[level + "s"]:
            print(f"{level} {p['rule']} {name(p['id'])}: {p['message']}")
    for s in result["slices"]:
        reasons = ", ".join(f"{kind} {ident}" for r in s["reasons"] for kind, ident in r.items())
        print(f"{s['state']} {s['id']}" + (f": {reasons}" if reasons else ""))


def main(argv=None):
    p = argparse.ArgumentParser(description="Build package checker.")
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check")
    c.add_argument("dir")
    c.add_argument("--slice", metavar="ID")
    c.add_argument("--json", action="store_true")
    args = p.parse_args(argv)

    try:
        checker = Checker(args.dir, load(args.dir))
    except Unreadable as e:
        print(e, file=sys.stderr)
        return 2
    checker.run()
    ok = not checker.errors
    result = {"contract": CONTRACT, "package": checker.package, "ok": ok,
              "errors": checker.errors, "warnings": checker.warnings,
              "slices": checker.states() if ok else []}
    state = {s["id"]: s["state"] for s in result["slices"]}
    if ok and args.slice is not None and args.slice not in state:
        print(f"{args.dir}: no slice {show(args.slice)}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(result))
    else:
        print_text(result)
    return 0 if ok and state.get(args.slice) != "blocked" else 1


if __name__ == "__main__":
    sys.exit(main())
