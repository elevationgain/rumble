#!/usr/bin/env python3
"""The mechanical half of Rumble's depth triage.

Usage (from the repo root, or with --config):
  depth.py settings
  depth.py minimum --paths FILE [--never]
  depth.py resolve --minimum DEPTH --proposed DEPTH
  depth.py sample --rate R --seed S

Depths, lowest first: light, standard, critical.

Settings live in an optional `## Settings` section of .claude/rumble.md,
one `key: value` per line, `# ...` and `<!-- ... -->` comments allowed:

  ## Settings

  profile: standard          # prototype | standard | critical
  critical_paths:            # path prefixes that force `critical`
    - src/auth/
  sample_rate: 0.2           # 0-1: share of light runs that get a review
  max_rounds: 4              # positive int

- settings: prints the settings as JSON, defaults filled in. No section
  means profile standard, no critical paths, sample_rate 0, max_rounds 4.
  Exit 1 naming each unknown key or bad value.
- minimum: prints {"minimum": DEPTH, "reasons": [...]} for the paths in
  FILE (one per line). The profile sets the floor (prototype -> light);
  a path under a critical_paths prefix gives critical; --never (the brief
  relies on a Ledger `never` outcome) raises the floor to standard.
- resolve: prints the higher of the two depths.
- sample: prints yes or no, the same every time for the same rate and
  seed. Rate 0 is always no, rate 1 always yes.

Standard library only.
"""

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

CONFIG = Path(".claude/rumble.md")
DEPTHS = ["light", "standard", "critical"]
PROFILES = {"prototype": "light", "standard": "standard", "critical": "critical"}
DEFAULTS = {"profile": "standard", "critical_paths": [], "sample_rate": 0,
            "max_rounds": 4}
COMMENT = re.compile(r"<!--.*?-->", re.S)
KEY = re.compile(r"^([A-Za-z_][\w-]*):\s*(.*)$")
ITEM = re.compile(r"^\s*-(?:\s+(.*))?$")


class Invalid(Exception):
    pass


def section(text):
    """Return [(line number, line)] of the `## Settings` section, comments
    removed, or None if there is no section. Inside it, a heading of level 2
    or deeper ends it; a `# ...` line is a comment."""
    text = COMMENT.sub(lambda m: "\n" * m.group(0).count("\n"), text)
    lines, inside = None, False
    for n, line in enumerate(text.splitlines(), 1):
        if not inside:
            if line.rstrip() == "## Settings":
                inside, lines = True, []
            continue
        if re.match(r"^#{2,6}\s", line):
            break
        lines.append((n, re.sub(r"(^|\s)#.*$", "", line).rstrip()))
    return lines


def normalise(path):
    while path.startswith("./"):
        path = path[2:]
    return path.rstrip("/")


def rate(value):
    """A float in [0, 1], or ValueError."""
    r = float(value)
    if not 0 <= r <= 1:
        raise ValueError(value)
    return r


def parse_settings(text):
    lines = section(text)
    settings = dict(DEFAULTS, critical_paths=[])
    if lines is None:
        return settings
    problems, seen, list_key = [], set(), None
    for n, line in lines:
        if not line.strip():
            continue
        item = ITEM.match(line)
        if item:
            value = (item.group(1) or "").strip()
            if list_key != "critical_paths":
                problems.append(f"line {n}: list item {value!r} outside critical_paths")
            elif not normalise(value):
                problems.append(f"line {n}: empty critical_paths prefix {value!r}")
            else:
                settings["critical_paths"].append(value)
            continue
        m = KEY.match(line)
        list_key = None
        if not m:
            problems.append(f"line {n}: not a setting: {line.strip()!r}")
            continue
        key, value = m.group(1), m.group(2).strip()
        if key not in DEFAULTS:
            problems.append(f"line {n}: unknown key {key!r} "
                            f"(known: {', '.join(DEFAULTS)})")
            continue
        if key in seen:
            problems.append(f"line {n}: duplicate key {key!r}")
            continue
        seen.add(key)
        if key == "profile":
            if value not in PROFILES:
                problems.append(f"line {n}: profile {value!r} is not one of "
                                f"{' | '.join(PROFILES)}")
            settings[key] = value
        elif key == "critical_paths":
            if value == "":
                list_key = key
            elif value != "[]":
                problems.append(f"line {n}: critical_paths takes a list of "
                                f"'  - prefix' lines, not {value!r}")
        elif key == "sample_rate":
            try:
                settings[key] = rate(value)
            except ValueError:
                problems.append(f"line {n}: sample_rate {value!r} is not a "
                                "number from 0 to 1")
        elif key == "max_rounds":
            if not re.fullmatch(r"\d+", value) or int(value) < 1:
                problems.append(f"line {n}: max_rounds {value!r} is not a "
                                "positive integer")
            else:
                settings[key] = int(value)
    if problems:
        raise Invalid("\n".join(problems))
    return settings


def minimum(settings, paths, never):
    floor = PROFILES[settings["profile"]]
    reasons = [f"profile {settings['profile']} sets the floor at {floor}"]
    prefixes = [(p, normalise(p)) for p in settings["critical_paths"]]
    for path in paths:
        clean = normalise(path)
        for raw, prefix in prefixes:
            if clean == prefix or clean.startswith(prefix + "/"):
                floor = "critical"
                reasons.append(f"{path} is under critical_paths prefix {raw}")
                break
    if never and DEPTHS.index(floor) < DEPTHS.index("standard"):
        floor = "standard"
        reasons.append("the brief relies on a Ledger never outcome: at least standard")
    elif never:
        reasons.append("the brief relies on a Ledger never outcome")
    return {"minimum": floor, "reasons": reasons}


def sample(r, seed):
    digest = hashlib.sha256(seed.encode()).digest()
    return int.from_bytes(digest[:8], "big") / 2 ** 64 < r


def main(argv=None):
    p = argparse.ArgumentParser(description="Rumble depth triage helper.")
    p.add_argument("--config", type=Path, default=CONFIG)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("settings")
    m = sub.add_parser("minimum")
    m.add_argument("--paths", type=Path, required=True)
    m.add_argument("--never", action="store_true")
    r = sub.add_parser("resolve")
    r.add_argument("--minimum", choices=DEPTHS, required=True)
    r.add_argument("--proposed", choices=DEPTHS, required=True)
    s = sub.add_parser("sample")
    s.add_argument("--rate", type=rate, required=True)
    s.add_argument("--seed", required=True)
    args = p.parse_args(argv)

    if args.cmd == "resolve":
        print(max(args.minimum, args.proposed, key=DEPTHS.index))
        return 0
    if args.cmd == "sample":
        print("yes" if sample(args.rate, args.seed) else "no")
        return 0
    text = args.config.read_text() if args.config.exists() else ""
    try:
        settings = parse_settings(text)
    except Invalid as e:
        print(f"{args.config}: bad ## Settings:\n{e}", file=sys.stderr)
        return 1
    if args.cmd == "settings":
        print(json.dumps(settings))
        return 0
    paths = [l.strip() for l in args.paths.read_text().splitlines() if l.strip()]
    print(json.dumps(minimum(settings, paths, args.never)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
