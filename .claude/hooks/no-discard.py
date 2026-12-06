# Copied from keeping_project .claude/hooks/no-discard.py at e2df80d18.
"""PreToolUse(Bash|PowerShell): refuse git commands that drop working-tree changes.

The user's uncommitted files live in this tree, so `checkout -- <path>`,
`restore` of the worktree and `stash` can take them without a word.
"""

import json
import re
import sys

command = json.load(sys.stdin).get("tool_input", {}).get("command", "")

GIT = r"\bgit(?:\s+-C\s+\S+)?(?:\s+-c\s+\S+)*\s+"
discards = [
    GIT + r"checkout\b[^|;&\n]*\s(?:--|\.)(?:\s|$)",
    GIT + r"restore\b(?![^|;&\n]*--staged)",
    GIT + r"restore\b[^|;&\n]*(?:--worktree|-W\b)",
    GIT + r"stash\b(?!\s+(?:list|show)\b)",
    # `--keep` refuses to drop a change: final-review step 8 moves a branch with it
    GIT + r"reset\b[^|;&\n]*--(?:hard|merge)\b",
    GIT + r"clean\b[^|;&\n]*\s-\w*f",
    GIT + r"checkout\b[^|;&\n]*\s(?:-f|--force)\b",
    GIT + r"switch\b[^|;&\n]*\s(?:-f|--force|--discard-changes)\b",
]
# check-commit.sh's throwaway worktree is the one tree nobody else writes to
throwaway = "keeping-check" in command
# a quoted string is text (a grep pattern, a commit message), not a command
bare = re.sub(r"'[^']*'|\"[^\"]*\"", "''", command)

if not throwaway and any(re.search(p, bare) for p in discards):
    reason = (
        "This drops working-tree changes, and the user's uncommitted files live in "
        "this tree. Copy a file aside before a probe and copy it back, "
        "or probe from a scratch folder."
    )
    print(
        json.dumps(
            {
                "hookSpecificOutput": {
                    "hookEventName": "PreToolUse",
                    "permissionDecision": "deny",
                    "permissionDecisionReason": reason,
                }
            }
        )
    )
