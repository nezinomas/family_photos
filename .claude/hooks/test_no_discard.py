# Copied from keeping_project .claude/hooks/test_no_discard.py at e2df80d18.
"""no-discard.py's verdicts.
Run: uv run pytest .claude/hooks/test_no_discard.py -p no:django -o addopts="" """

import json
import subprocess
import sys
from pathlib import Path

import pytest

HOOK = Path(__file__).with_name("no-discard.py")


def _denied(command: str) -> bool:
    run = subprocess.run(
        [sys.executable, str(HOOK)],
        input=json.dumps({"tool_input": {"command": command}}),
        capture_output=True,
        text=True,
    )
    return '"deny"' in run.stdout


@pytest.mark.parametrize(
    ("command", "denied"),
    [
        pytest.param("git checkout -- project/a.py", True, id="checkout_path"),
        pytest.param("git checkout .", True, id="checkout_dot"),
        pytest.param("git restore project/a.py", True, id="restore"),
        pytest.param(
            "git restore --staged --worktree a.py", True, id="restore_worktree"
        ),
        pytest.param("git -C .plans stash", True, id="stash_in_subrepo"),
        pytest.param("git stash pop", True, id="stash_pop"),
        pytest.param("git reset --hard HEAD", True, id="reset_hard"),
        pytest.param("git -C .plans reset --merge", True, id="reset_merge"),
        pytest.param("git clean -fd", True, id="clean_force"),
        pytest.param("git checkout -f master", True, id="checkout_force"),
        pytest.param("git switch --discard-changes main", True, id="switch_discard"),
        pytest.param("git reset HEAD a.py", False, id="reset_unstage"),
        pytest.param("git reset --soft HEAD~1", False, id="reset_soft"),
        pytest.param("git reset --keep abc1234", False, id="reset_keep"),
        pytest.param("git clean -n", False, id="clean_dry_run"),
        pytest.param("grep -n 'git restore a.py' notes.md", False, id="quoted_text"),
        pytest.param('git commit -m "no git stash here"', False, id="quoted_message"),
        pytest.param("git restore --staged a.py", False, id="unstage"),
        pytest.param("git stash list", False, id="stash_list"),
        pytest.param("git checkout -b topic", False, id="new_branch"),
        pytest.param("git -C ../keeping-check checkout -- a.py", False, id="throwaway"),
    ],
)
def test_refuses_only_what_drops_working_tree_changes(command, denied):
    assert _denied(command) is denied
