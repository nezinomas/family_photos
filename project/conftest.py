import os
import shutil
import tempfile
from collections.abc import Callable
from contextlib import ExitStack
from pathlib import Path

import pytest
from django.db import connection
from hypothesis import settings as hypothesis_settings

from .users.tests.factories import UserFactory

# 20 examples a test while working; the gate (CI, check.sh) tries 100, the same
# ones every run, so a red run can be repeated (keeping_project tests.md)
hypothesis_settings.register_profile("dev", max_examples=20)
hypothesis_settings.register_profile("gate", max_examples=100, derandomize=True)
hypothesis_settings.load_profile("dev")


@pytest.hookimpl(tryfirst=True)
def pytest_configure(config):
    # pytest's shared temp root keeps a pytest-current link every run tidies at exit;
    # on Windows a broken one fails every run after its last test, so each run owns one
    if config.option.basetemp or hasattr(config, "workerinput"):
        return

    root = Path(tempfile.gettempdir()) / "family-photos-pytest"
    root.mkdir(exist_ok=True)
    basetemp = tempfile.mkdtemp(dir=root)
    config.option.basetemp = basetemp
    config.add_cleanup(lambda: shutil.rmtree(basetemp, ignore_errors=True))


def pytest_xdist_auto_num_workers(config):
    # On MariaDB every worker builds its own test database and drops it at the end
    # (no --reuse-db): four builds are quicker than one per core. None: xdist decides.
    if os.environ.get("DB_HOST"):
        return 4
    return None


def pytest_collection_modifyitems(config, items):
    if connection.vendor == "mysql":
        return
    skip = pytest.mark.skip(reason="shows only on MariaDB (set DB_HOST)")
    for item in items:
        if "mariadb" in item.keywords:
            item.add_marker(skip)


@pytest.fixture(autouse=True)
def media_root(settings, tmp_path):
    root = tmp_path / "media"
    root.mkdir()
    settings.MEDIA_ROOT = str(root)
    return root


@pytest.fixture
def member(db):
    return UserFactory(username="ona")


@pytest.fixture
def staff(db):
    return UserFactory(username="admin", is_staff=True)


@pytest.fixture
def member_client(client, member):
    client.force_login(member)
    return client


@pytest.fixture
def staff_client(client, staff):
    client.force_login(staff)
    return client


class _Meanwhile:
    """A database wrapper that runs `change` once, just before the `nth` statement
    starting with `sql` (quotes left out, so it reads the same on every backend)."""

    def __init__(self, sql: str, change: Callable[[], object], nth: int) -> None:
        self.sql, self.change, self.left = sql, change, nth

    def __call__(self, execute, sql, params, many, context):
        if self.left and sql.replace('"', "").replace("`", "").startswith(self.sql):
            self.left -= 1
            if not self.left:
                # the change's own statements pass through: left is 0 by now
                self.change()
        return execute(sql, params, many, context)


@pytest.fixture
def meanwhile():
    """meanwhile(sql, change, nth=1): another member's write landing between two
    of the site's own statements, through Django's own database hook rather than
    by patching the site's code. The change runs inside the site's transaction:
    a site savepoint that rolls back takes the change with it, so a rival that
    must outlast a retry is arranged again before the retry's statement."""
    with ExitStack() as stack:

        def arrange(sql: str, change: Callable[[], object], nth: int = 1) -> None:
            stack.enter_context(
                connection.execute_wrapper(_Meanwhile(sql, change, nth))
            )

        yield arrange
