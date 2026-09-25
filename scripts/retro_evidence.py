#!/usr/bin/env python3
"""Collect the post-handoff evidence for a merged Rumble PR.

Usage: retro_evidence.py <PR#>

Run from a clone of the repo whose `origin` hosts the PR, with `gh`
authenticated for it. Reads the PR, parses `Rumble run: <run_id> · handoff
<sha>` from its body, and gathers what happened after handoff:

- commits on the PR head after <handoff> (first-parent, no merges, so an
  "Update branch" merge of the base doesn't count), ignoring anything that
  only touches `.claude/rumble/`, with their patches
- human review, inline and conversation comments from people with write
  access (author_association OWNER, MEMBER or COLLABORATOR), read through
  the REST API, where bots show as `type: Bot`. Bots, outsiders, empty
  review bodies and earlier retro comments are excluded: on a public repo
  anyone can comment, and a comment must not be able to trigger a paid
  model run or feed it instructions.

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
# People who can push to the repo. Anyone else's comment is not evidence.
TRUSTED = {"OWNER", "MEMBER", "COLLABORATOR"}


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
    return user.get("type") == "Bot" or (user.get("login") or "").endswith("[bot]")


def keep(item):
    """A REST review or comment that counts as human evidence."""
    body = item.get("body") or ""
    return (bool(body.strip())
            and not is_bot(item.get("user"))
            and item.get("author_association") in TRUSTED
            and RETRO_MARKER not in body)


def author(item):
    return (item.get("user") or {}).get("login")


def human_comments(reviews, inline, conversation):
    out = []
    for r in reviews:
        if keep(r):
            out.append({
                "kind": "review",
                "author": author(r),
                "state": r.get("state"),
                "body": r["body"],
            })
    for c in inline:
        if keep(c):
            out.append({
                "kind": "inline",
                "author": author(c),
                "path": c.get("path"),
                "line": c.get("line") if c.get("line") is not None else c.get("original_line"),
                "body": c["body"],
                "url": c.get("html_url"),
            })
    for c in conversation:
        if keep(c):
            out.append({
                "kind": "conversation",
                "author": author(c),
                "body": c["body"],
                "url": c.get("html_url"),
            })
    return out


def rest_list(path):
    return parse_json_stream(run(
        "gh", "api", f"repos/{{owner}}/{{repo}}/{path}", "--paginate",
    ).stdout)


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
        "number,title,url,state,body,headRefName,baseRefName",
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

    # REST, not `gh pr view --json reviews,comments`: GraphQL shows a bot as a
    # bare login ("github-actions") with nothing marking it as a bot.
    result["comments"] = human_comments(
        rest_list(f"pulls/{pr}/reviews"),
        rest_list(f"pulls/{pr}/comments"),
        rest_list(f"issues/{pr}/comments"),
    )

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
