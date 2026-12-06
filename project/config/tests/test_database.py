import pytest
from django.db import connection

pytestmark = [pytest.mark.mariadb, pytest.mark.django_db]


def test_tests_run_on_mariadb_with_lithuanian_collation():
    with connection.cursor() as cursor:
        cursor.execute("SELECT @@collation_database")
        (collation,) = cursor.fetchone()

    assert (connection.vendor, collation) == (
        "mysql",
        "utf8mb4_uca1400_lithuanian_as_ci",
    )
