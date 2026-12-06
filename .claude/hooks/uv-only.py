# Copied from keeping_project .claude/hooks/uv-only.py at e2df80d18.
"""PreToolUse(Bash|PowerShell): refuse a bare `python` or a `.venv/Scripts/` path."""

import json
import re
import sys

command = json.load(sys.stdin).get("tool_input", {}).get("command", "")
# a heredoc or here-string body is text for a file, not a command line
HEREDOC = r"<<-?\s*(['\"]?)(\w+)\1[^\n]*\n.*?^\s*\2\s*$"
HERESTRING = r"@(['\"])\n.*?^\1@"
command = re.sub(HEREDOC, "", command, flags=re.M | re.S)
command = re.sub(HERESTRING, "", command, flags=re.M | re.S)
# `uv run python …`, `uvx`, and the hooks' own `python "$CLAUDE_PROJECT_DIR/…"` pass
# a command's start, past any `VAR=value ` prefixes
START = r"(?:^|[|;&(]|\bthen\s|\bdo\s)\s*(?:\w+=\S*\s+)*"
TOOLS = r"(?:python3?|py|pytest|ruff|django-admin)(?:\.exe)?\s"
bare = re.search(START + TOOLS + r"(?!\"?\$CLAUDE_PROJECT_DIR)", command, re.M)
venv = re.search(r"\.venv[\\/](?:Scripts|bin)[\\/]", command)

if bare or venv:
    reason = (
        "Run Python through uv (CLAUDE.md *Commands*): `uv run python …`, "
        "`uv run pytest …`, `uv run ruff …`."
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
