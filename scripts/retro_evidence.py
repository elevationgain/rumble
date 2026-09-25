#!/usr/bin/env python3
"""Collect the post-handoff evidence for a merged Rumble PR.

Usage: retro_evidence.py <PR#>

Run from a clone of the repo whose `origin` hosts the PR, with `gh`
authenticated for it. Reads the PR, parses `Rumble run: <run_id> · handoff
<sha>` from its body, and gathers what happened after handoff:

- commits on the PR head after <handoff> (first-parent, no merges, so an
  "Update branch" merge of the base doesn't count), ignoring anything that
  only touches `.claude/rumble/`, with their patches
- human review, inline and conversation comments (bots, empty review
  bodies and earlier retro comments excluded)

If <handoff> isn't an ancestor of the head (the branch was rebased after
handoff), commits are unusable: only comments count and `rebased` is true.

Prints JSON to stdout. Exit codes:
  0   evidence found: run the retro
  10  not a Rumble PR, or nothing changed and nobody commented: do nothing
  1   anything went wrong (gh or git failed)

Standard library only.
"""

import json
import re
import subprocess
import sys

ACT, SKIP = 0, 10

RUN_LINE = re.compile(
    r"Rumble run:\s*`?([^\s`]+)`?\s*·\s*handoff\s+`?([0-9a-fA-F]{7,40})`?"
)
# Marks a comment posted by /rumble:retro itself; never evidence.
RETRO_MARKER = "<!-- rumble-retro -->"
PATHSPEC = ["--", ".", ":(exclude).claude/rumble"]


class Failure(Exception):
    pass


def run(*cmd, check=True):
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if check and proc.returncode != 0:
        raise Failure(f"{' '.join(cmd)} failed ({proc.returncode}): {proc.stderr.strip()}")
    return proc


def git(*args, check=True):
    return run("git", *args, check=check)


def parse_json_stream(text):
    """Parse `gh api --paginate` output: one JSON array per page, concatenated."""
    decoder = json.JSONDecoder()
    items, i = [], 0
    while True:
        while i < len(text) and text[i].isspace():
            i += 1
        if i >= len(text):
            return items
        page, i = decoder.raw_decode(text, i)
        items.extend(page if isinstance(page, list) else [page])


def is_bot(user):
    user = user or {}
    login = user.get("login") or ""
    return bool(user.get("is_bot")) or user.get("type") == "Bot" or login.endswith("[bot]")


def keep(user, body):
    return bool((body or "").strip()) and not is_bot(user) and RETRO_MARKER not in body


def human_comments(pr_view, inline):
    out = []
    for r in pr_view.get("reviews") or []:
        if keep(r.get("author"), r.get("body")):
            out.append({
                "kind": "review",
                "author": (r.get("author") or {}).get("login"),
                "state": r.get("state"),
                "body": r["body"],
            })
    for c in inline:
        if keep(c.get("user"), c.get("body")):
            out.append({
                "kind": "inline",
                "author": (c.get("user") or {}).get("login"),
                "path": c.get("path"),
                "line": c.get("line") if c.get("line") is not None else c.get("original_line"),
                "body": c["body"],
                "url": c.get("html_url"),
            })
    for c in pr_view.get("comments") or []:
        if keep(c.get("author"), c.get("body")):
            out.append({
                "kind": "conversation",
                "author": (c.get("author") or {}).get("login"),
                "body": c["body"],
                "url": c.get("url"),
            })
    return out


def post_handoff_commits(handoff, head):
    """Commits after handoff that touch something outside .claude/rumble/, and their patches."""
    rng = f"{handoff}..{head}"
    log = git("log", "--first-parent", "--no-merges", "--reverse",
              "--format=%H%x09%s", rng, *PATHSPEC).stdout
    commits = []
    for line in log.splitlines():
        sha, _, subject = line.partition("\t")
        commits.append({"sha": sha, "subject": subject})
    diff = ""
    if commits:
        diff = git("log", "-p", "--first-parent", "--no-merges", "--reverse",
                   "--format=commit %H%n%s%n", rng, *PATHSPEC).stdout
    return commits, diff


def is_ancestor(handoff, head):
    if git("cat-file", "-e", f"{handoff}^{{commit}}", check=False).returncode != 0:
        return False
    return git("merge-base", "--is-ancestor", handoff, head, check=False).returncode == 0


def collect(pr):
    view = json.loads(run(
        "gh", "pr", "view", str(pr), "--json",
        "number,title,url,state,body,headRefName,baseRefName,reviews,comments",
    ).stdout)
    result = {
        "pr": pr,
        "title": view.get("title"),
        "url": view.get("url"),
        "state": view.get("state"),
        "base": view.get("baseRefName"),
        "head_ref": view.get("headRefName"),
        "run_id": None,
        "handoff": None,
        "head": None,
        "rebased": False,
        "commits": [],
        "diff": "",
        "comments": [],
        "act": False,
        "reason": "",
    }
    m = RUN_LINE.search(view.get("body") or "")
    if not m:
        result["reason"] = "not a Rumble PR: no 'Rumble run:' line in the body"
        return SKIP, result
    result["run_id"], handoff = m.group(1), m.group(2).lower()
    result["handoff"] = handoff

    git("fetch", "--no-tags", "-q", "origin", f"pull/{pr}/head")
    head = git("rev-parse", "FETCH_HEAD").stdout.strip()
    result["head"] = head

    if is_ancestor(handoff, head):
        result["commits"], result["diff"] = post_handoff_commits(handoff, head)
    else:
        result["rebased"] = True

    inline = parse_json_stream(run(
        "gh", "api", f"repos/{{owner}}/{{repo}}/pulls/{pr}/comments", "--paginate",
    ).stdout)
    result["comments"] = human_comments(view, inline)

    if result["commits"] or result["comments"]:
        result["act"] = True
        result["reason"] = (f"{len(result['commits'])} post-handoff commit(s), "
                            f"{len(result['comments'])} human comment(s)")
        return ACT, result
    result["reason"] = ("rebased after handoff and no human comments" if result["rebased"]
                        else "merged as handed off: no post-handoff changes and no human comments")
    return SKIP, result


def main(argv):
    if len(argv) != 2 or not argv[1].isdigit():
        print("usage: retro_evidence.py <PR#>", file=sys.stderr)
        return 1
    try:
        code, result = collect(int(argv[1]))
    except (Failure, ValueError) as e:
        print(f"retro_evidence: {e}", file=sys.stderr)
        return 1
    json.dump(result, sys.stdout, indent=2)
    sys.stdout.write("\n")
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv))
