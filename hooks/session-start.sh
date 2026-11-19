#!/bin/sh
# If the project has a Rumble config, tell the session to route code
# changes through the loop. No config, no output: Rumble stays dormant.

root="${CLAUDE_PROJECT_DIR:-$(git rev-parse --show-toplevel 2>/dev/null || pwd)}"

# In the Rumble repo itself, warn if the installed plugin is older than
# origin/main. Silent everywhere else, and never fails the session.
python3 "$(dirname "$0")/../scripts/version_check.py" "$root" 2>/dev/null || true

[ -f "$root/.claude/rumble.md" ] || exit 0

cat <<'MSG'
Rumble is active in this repo (.claude/rumble.md exists).

When the user asks for a code change that would end up in a PR (a feature,
a fix, a refactor, a plan section, tests), don't make the edits yourself.
Invoke the `rumble:implement` skill with their request, or with the plan
file and section, as its argument. It runs the implementer → reviewer loop
and opens the PR.

Don't use Rumble for:
- questions, explanations, investigation or code reading
- edits with no code in them: docs, plans, prose
- one-line trivial fixes the user wants done directly
- anything where the user says "no rumble", "skip rumble" or "just do it"

If you're unsure whether a request qualifies, ask in one line.
MSG
