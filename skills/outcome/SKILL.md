---
name: outcome
description: Add one outcome (something the software does, or must never do) to this repo's Rumble Ledger as proposed. Use when the user runs /rumble:outcome <statement>.
argument-hint: <statement>
---

# /rumble:outcome

Adds one entry to `.claude/rumble/ledger.md` as `proposed`.

Input: `$ARGUMENTS`, the statement. If it's empty, ask for one in one line.

1. Keep the developer's words. Only trim it to one line.
2. Pick `kind`: `never` if it says what must never happen ("never…",
   "must not…"), otherwise `does`.
3. From the repo root, run:

   ```
   python3 ${CLAUDE_PLUGIN_ROOT}/scripts/ledger.py add --kind <never|does> --origin "manual <YYYY-MM-DD> (\"<statement>\")" "<statement>"
   ```

   Quote the arguments for the shell. If the statement duplicates an
   existing entry (same words once case, punctuation and whitespace are
   ignored), the script merges the origin into that entry instead of
   adding one.
4. Report the script's one line: the new ID, or the entry it merged into.
   If it refused because the ledger is invalid, show the problems it named.

Never set `approved`, and never edit the entry's status. Approval is the
developer's: they say "approve O-NNN" in their own prompt.
