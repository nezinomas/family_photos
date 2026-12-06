# Copied from keeping_project .claude/hooks/test_uv_only.py at e2df80d18.
"""uv-only.py's verdicts.
Run: uv run pytest .claude/hooks/test_uv_only.py -p no:django -o addopts="" """

import json
import subprocess
import sys
from pathlib import Path

import pytest

HOOK = Path(__file__).with_name("uv-only.py")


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
        pytest.param("python manage.py shell", True, id="bare_python"),
        pytest.param("cd x && pytest -q", True, id="bare_pytest"),
        pytest.param(".venv/Scripts/python.exe -V", True, id="venv_path"),
        pytest.param("uv run python manage.py shell", False, id="uv_run"),
        pytest.param(
            "cat > log.md <<'EOF'\nruff clean, pytest green\nEOF\nuv run python a.py",
            False,
            id="doc_heredoc",
        ),
        pytest.param(
            "cat > a.sh <<EOF\nx\nEOF\npython a.py", True, id="bare_after_heredoc"
        ),
        pytest.param(
            "$s = @'\npytest -q\n'@\nuv run ruff check", False, id="herestring"
        ),
    ],
)
def test_uv_only(command, denied):
    assert _denied(command) == denied
