#!/usr/bin/env python3
"""Read, check and update a repo's Rumble Ledger (.claude/rumble/ledger.md).

Usage (from the repo root, or with --root):
  ledger.py validate [path]
  ledger.py add --kind never|does --origin TEXT STATEMENT
  ledger.py approve ID...
  ledger.py verify ID --sha SHA --output FILE
  ledger.py regress ID

Each entry has this shape, one field per line; `notes:` is optional and
`none` marks an empty proof or evidence:

  ### O-012 · A removed member loses access within 30 s
  kind: never
  status: approved
  proof: tests/integration/gate.test.mjs › "removed member is locked out"
  evidence: .claude/rumble/evidence/O-012.txt (gate output) · verified at a1b2c3d, 2026-11-19
  origin: session 2026-11-19 ("deleting a members row should cut access")

- validate: exit 1 naming each problem (bad header, unknown kind or status,
  missing or unknown field, duplicate ID, `verified` without proof or
  evidence). A missing ledger is valid.
- add: appends a `proposed` entry with the next free ID, unless an entry
  with the same statement (ignoring case, punctuation and whitespace)
  exists; then the new origin is appended to that entry instead.
- approve: proposed -> approved. Any other status is skipped and reported.
  Only the developer's own prompt should lead here.
- verify: copies FILE (gate output) to .claude/rumble/evidence/<ID>.txt and
  marks an approved, verified or regressed entry `verified` at SHA. Needs a
  proof line. A proposed or retired entry is skipped.
- regress: approved or verified -> regressed.

Every command but validate refuses to touch an invalid ledger. Standard
library only.
"""

import argparse
import datetime
import re
import shutil
import sys
from pathlib import Path

LEDGER = Path(".claude/rumble/ledger.md")
EVIDENCE = Path(".claude/rumble/evidence")
KINDS = {"never", "does"}
STATUSES = {"proposed", "approved", "verified", "regressed", "retired"}
REQUIRED = ["kind", "status", "proof", "evidence", "origin"]
OPTIONAL = ["notes"]
HEADER = re.compile(r"^### (O-(\d{3,})) · (\S.*)$")
FIELD = re.compile(r"^([a-z]+):(?: (.*))?$")
PREAMBLE = (
    "# Outcome Ledger\n\n"
    "What this project does and must never do, in plain language. Rumble\n"
    "proposes entries; only the developer moves one from `proposed` to\n"
    "`approved`. `verified` means a passing test names the outcome and\n"
    "evidence from that run is under `.claude/rumble/evidence/`.\n"
)


class Invalid(Exception):
    pass


def empty(value):
    return value.strip() in ("", "none")


def parse(lines):
    """Return (entries, problems). Each entry: id, num, title, line, fields
    {name: (line index, value)}."""
    entries, problems = [], []
    current = None
    for i, line in enumerate(lines):
        if line.startswith("### "):
            m = HEADER.match(line)
            if not m:
                problems.append(f"line {i + 1}: bad header {line!r} "
                                "(want '### O-NNN · statement')")
                current = None
                continue
            current = {"id": m.group(1), "num": int(m.group(2)), "title": m.group(3),
                       "line": i, "fields": {}}
            entries.append(current)
        elif current is not None and line.strip():
            m = FIELD.match(line)
            name = m.group(1) if m else None
            if name not in REQUIRED + OPTIONAL:
                problems.append(f"line {i + 1}: {current['id']}: not a field: {line!r}")
            elif name in current["fields"]:
                problems.append(f"line {i + 1}: {current['id']}: {name} given twice")
            else:
                current["fields"][name] = (i, m.group(2) or "")

    seen = {}
    for e in entries:
        where = f"line {e['line'] + 1}: {e['id']}"
        f = {k: v for k, (_, v) in e["fields"].items()}
        for name in REQUIRED:
            if name not in f:
                problems.append(f"{where}: missing {name}:")
        if "kind" in f and f["kind"] not in KINDS:
            problems.append(f"{where}: unknown kind {f['kind']!r} (want never or does)")
        if "status" in f and f["status"] not in STATUSES:
            problems.append(f"{where}: unknown status {f['status']!r} "
                            f"(want one of {', '.join(sorted(STATUSES))})")
        if f.get("status") == "verified":
            for name in ("proof", "evidence"):
                if name in f and empty(f[name]):
                    problems.append(f"{where}: verified with no {name}")
        if e["num"] in seen:
            problems.append(f"{where}: duplicate ID (also line {seen[e['num']] + 1})")
        else:
            seen[e["num"]] = e["line"]
    return entries, problems


def norm(statement):
    return " ".join(re.sub(r"[^\w\s]", " ", statement.lower()).split())


def one_line(text):
    return " ".join(text.split())


class Ledger:
    def __init__(self, root):
        self.path = Path(root) / LEDGER
        self.root = Path(root)
        self.lines = self.path.read_text().splitlines() if self.path.exists() else []
        self.entries, problems = parse(self.lines)
        if problems:
            raise Invalid("\n".join(problems))

    def find(self, oid):
        m = re.fullmatch(r"[Oo]-(\d+)", oid)
        num = int(m.group(1)) if m else None
        return next((e for e in self.entries if e["num"] == num), None)

    def get(self, entry, name):
        return entry["fields"][name][1]

    def set(self, entry, name, value):
        i, _ = entry["fields"][name]
        self.lines[i] = f"{name}: {value}"
        entry["fields"][name] = (i, value)

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text("\n".join(self.lines) + "\n")


def add(root, statement, kind, origin):
    ledger = Ledger(root)
    statement, origin = one_line(statement), one_line(origin)
    for e in ledger.entries:
        if norm(e["title"]) == norm(statement):
            origins = ledger.get(e, "origin")
            if origin in origins:
                return f"{e['id']} already records this"
            ledger.set(e, "origin", f"{origins} · {origin}")
            ledger.save()
            return f"merged into {e['id']}"
    num = max((e["num"] for e in ledger.entries), default=0) + 1
    oid = f"O-{num:03d}"
    if not ledger.lines:
        ledger.lines = PREAMBLE.splitlines()
    ledger.lines += ["", f"### {oid} · {statement}", f"kind: {kind}", "status: proposed",
                     "proof: none", "evidence: none", f"origin: {origin}"]
    ledger.save()
    return f"added {oid} (proposed)"


def change_status(root, ids, allowed, new, extra=None):
    """Move each entry whose status is in `allowed` to `new`. Returns
    (messages, ok); ok is False if an ID wasn't found or `extra` refused."""
    ledger = Ledger(root)
    messages, ok, changed = [], True, False
    for oid in ids:
        e = ledger.find(oid)
        if e is None:
            messages.append(f"{oid}: no such entry")
            ok = False
            continue
        status = ledger.get(e, "status")
        if status not in allowed:
            messages.append(f"skipped {e['id']} (status {status})")
            continue
        if extra:
            refusal = extra(ledger, e)
            if refusal:
                messages.append(f"{e['id']}: {refusal}")
                ok = False
                continue
        ledger.set(e, "status", new)
        messages.append(f"{new} {e['id']}")
        changed = True
    if changed:
        ledger.save()
    return messages, ok


def approve(root, ids):
    return change_status(root, ids, {"proposed"}, "approved")


def verify(root, oid, sha, output):
    def record(ledger, e):
        if empty(ledger.get(e, "proof")):
            return "no proof: line, so it can't be verified"
        dest = EVIDENCE / f"{e['id']}.txt"
        (ledger.root / EVIDENCE).mkdir(parents=True, exist_ok=True)
        shutil.copyfile(output, ledger.root / dest)
        ledger.set(e, "evidence", f"{dest.as_posix()} (gate output) · verified at "
                                  f"{sha[:7]}, {datetime.date.today().isoformat()}")
        return None

    return change_status(root, [oid], {"approved", "verified", "regressed"}, "verified",
                         record)


def regress(root, oid):
    return change_status(root, [oid], {"approved", "verified"}, "regressed")


def main(argv=None):
    p = argparse.ArgumentParser(description="Rumble Ledger tool.")
    p.add_argument("--root", default=".", help="repo root (default: current directory)")
    sub = p.add_subparsers(dest="cmd", required=True)
    v = sub.add_parser("validate")
    v.add_argument("path", nargs="?")
    a = sub.add_parser("add")
    a.add_argument("--kind", required=True, choices=sorted(KINDS))
    a.add_argument("--origin", required=True)
    a.add_argument("statement")
    ap = sub.add_parser("approve")
    ap.add_argument("ids", nargs="+")
    ve = sub.add_parser("verify")
    ve.add_argument("id")
    ve.add_argument("--sha", required=True)
    ve.add_argument("--output", required=True, help="gate output to keep as evidence")
    r = sub.add_parser("regress")
    r.add_argument("id")
    args = p.parse_args(argv)

    try:
        if args.cmd == "validate":
            path = Path(args.path) if args.path else Path(args.root) / LEDGER
            if not path.exists():
                return 0
            _, problems = parse(path.read_text().splitlines())
            for problem in problems:
                print(f"{path}: {problem}")
            return 1 if problems else 0
        if args.cmd == "add":
            print(add(args.root, args.statement, args.kind, args.origin))
            return 0
        if args.cmd == "approve":
            messages, ok = approve(args.root, args.ids)
        elif args.cmd == "verify":
            messages, ok = verify(args.root, args.id, args.sha, args.output)
        else:
            messages, ok = regress(args.root, args.id)
        print("\n".join(messages))
        return 0 if ok else 1
    except Invalid as e:
        print(f"ledger is invalid; fix it first:\n{e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
