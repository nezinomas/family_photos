import pytest
from django.db import IntegrityError

from ..models import Person, Place

pytestmark = [pytest.mark.mariadb, pytest.mark.django_db]


@pytest.mark.xfail(
    strict=True,
    reason="MariaDB does not build the Lower(name) constraint; Stage 8 makes name unique",
)
@pytest.mark.parametrize("model", [Person, Place])
def test_name_is_unique_in_any_case(model):
    model.objects.create(name="Šiauliai")

    with pytest.raises(IntegrityError):
        model.objects.create(name="ŠIAULIAI")
