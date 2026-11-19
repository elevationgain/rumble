#!/usr/bin/env python3
"""Warn when the installed Rumble plugin is older than this repo's origin/main.

Usage: version_check.py [project_dir]

Called by the SessionStart hook. Acts only in the Rumble repo itself: when
`git show origin/main:.claude-plugin/plugin.json` succeeds in project_dir
(default: cwd) and names the plugin `rumble`. Compares its `version` with
the installed one in $CLAUDE_PLUGIN_ROOT/.claude-plugin/plugin.json and, if
origin/main is strictly newer, prints one line. No fetch: it uses whatever
origin/main already holds.

Prints nothing and exits 0 in every other case, including any error.

Standard library only.
"""

import json
import os
import re
import subprocess
import sys

MANIFEST = ".claude-plugin/plugin.json"
SEMVER = re.compile(r"(\d+)\.(\d+)\.(\d+)")


def parse(version):
    m = SEMVER.fullmatch(version) if isinstance(version, str) else None
    return tuple(int(p) for p in m.groups()) if m else None


def newer(a, b):
    """True if version string a is strictly newer than b."""
    return parse(a) > parse(b)


def manifest_version(text, name=None):
    data = json.loads(text)
    if not isinstance(data, dict) or (name and data.get("name") != name):
        return None
    version = data.get("version")
    return version if parse(version) else None


def check(project_dir):
    root = os.environ.get("CLAUDE_PLUGIN_ROOT")
    if not root:
        return None
    with open(os.path.join(root, MANIFEST)) as f:
        installed = manifest_version(f.read())
    r = subprocess.run(["git", "show", f"origin/main:{MANIFEST}"], cwd=project_dir,
                       capture_output=True, text=True, timeout=3)
    if r.returncode != 0:
        return None
    upstream = manifest_version(r.stdout, name="rumble")
    if not installed or not upstream or not newer(upstream, installed):
        return None
    return (f"The installed Rumble plugin ({installed}) is older than origin/main "
            f"({upstream}): run `claude plugin marketplace update rumble && "
            f"claude plugin update rumble@rumble`, then restart Claude Code.")


def main():
    try:
        line = check(sys.argv[1] if len(sys.argv) > 1 else ".")
    except Exception:
        return
    if line:
        print(line)


if __name__ == "__main__":
    main()
