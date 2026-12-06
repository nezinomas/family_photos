""".githooks/family-data.sh's verdicts on `git diff --numstat` rows.
Run: uv run pytest .claude/hooks/test_family_data.py -p no:django -o addopts="" """

import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parents[2] / ".githooks" / "family-data.sh"


def _blocked(row: str) -> bool:
    run = subprocess.run(
        ["sh", str(SCRIPT)], input=row + "\n", capture_output=True, text=True
    )
    return run.returncode != 0


@pytest.mark.parametrize(
    "row, blocked",
    [
        pytest.param("10\t0\tbackup/family-photos.sql", True, id="sql_dump"),
        pytest.param("10\t0\tFAMILY.SQL", True, id="sql_upper"),
        pytest.param("5\t0\tdata/people.csv", True, id="csv_export"),
        pytest.param("5\t0\tmanifest.csv", True, id="manifest"),
        pytest.param("5\t0\tdb.dump", True, id="dump"),
        pytest.param("5\t0\tfamily-photos.sql.gz", True, id="sql_gz"),
        pytest.param("-\t-\tmedia/photos/0001/front.jpg", True, id="photo"),
        pytest.param("2\t0\tproject/static/data/sizes.csv", False, id="site_csv"),
        pytest.param("2\t0\tproject/photos/sqlite.py", False, id="sql_in_name"),
        pytest.param("2\t0\tproject/photos/views.py", False, id="code"),
    ],
)
def test_family_data_verdict(row, blocked):
    assert _blocked(row) is blocked
