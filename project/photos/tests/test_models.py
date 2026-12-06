import pytest
from django.db import IntegrityError, connection

from ..models import Collection, Person, Place

pytestmark = [pytest.mark.mariadb, pytest.mark.django_db]


@pytest.mark.parametrize("model", [Person, Place, Collection])
def test_name_is_unique_in_any_case_under_the_lithuanian_collation(model):
    model.objects.create(name="Šiauliai")

    with pytest.raises(IntegrityError, match="Duplicate entry"):
        model.objects.create(name="ŠIAULIAI")


@pytest.mark.parametrize("model", [Person, Place, Collection])
def test_a_name_typed_in_another_case_reuses_the_row(model):
    first = model.objects.create(name="Šiauliai")

    (same, other) = model.objects.named(["šiauliai", "Siauliai"])

    assert same == first
    assert other != first


@pytest.mark.parametrize("model", [Person, Place, Collection])
def test_the_name_column_takes_the_lithuanian_collation(model):
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT collation_name FROM information_schema.columns"
            " WHERE table_schema = DATABASE() AND table_name = %s"
            " AND column_name = 'name'",
            [model._meta.db_table],
        )
        (collation,) = cursor.fetchone()

    assert collation == "utf8mb4_uca1400_lithuanian_as_ci"


@pytest.mark.parametrize("model", [Person, Place, Collection])
def test_names_differing_by_a_lithuanian_letter_are_two(model):
    model.objects.create(name="Vytas")
    model.objects.create(name="Jūratė")

    rows = model.objects.named(["Vitas", "Jurate", "VYTAS"])

    assert [r.name for r in rows] == ["Vitas", "Jurate", "Vytas"]
