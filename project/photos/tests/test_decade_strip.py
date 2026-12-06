import re

import pytest
from django.urls import reverse

from ..models import Collection
from .factories import PersonFactory, PhotoFactory, PlaceFactory

pytestmark = pytest.mark.django_db


def strip(response) -> list[tuple[str, str, bool]]:
    """(label, href, current) of each link in the gallery's decade strip."""
    nav = re.search(
        r'<nav class="decades".*?</nav>', response.content.decode(), re.S
    ).group(0)
    return [
        (label.strip(), href.replace("&amp;", "&"), bool(current))
        for href, current, label in re.findall(
            r'<a class="decades__link" href="([^"]*)"( aria-current="true")?>([^<]*)</a>',
            nav,
        )
    ]


def test_the_decade_strip_jumps_to_each_decade(member_client):
    PhotoFactory(number=1, year=1952)
    PhotoFactory(number=2, year=1961)
    PhotoFactory(number=3)

    response = member_client.get(reverse("photos:gallery"))

    assert strip(response) == [
        ("Visi", "/", True),
        ("1950-ieji", "/?decade=1950", False),
        ("1960-ieji", "/?decade=1960", False),
        ("Be metų", "/?decade=be-datos", False),
    ]


def test_the_decade_strip_keeps_the_other_filters_and_drops_the_page(member_client):
    ona = PersonFactory(name="Ona")
    PhotoFactory(number=1, year=1952).people.add(ona)

    response = member_client.get(
        reverse("photos:gallery"),
        {"person": ona.pk, "decade": "1950", "iki": "2", "tvarka": "naujausios"},
    )

    assert strip(response)[:2] == [
        ("Visi", f"/?person={ona.pk}&tvarka=naujausios", False),
        ("1950-ieji", f"/?person={ona.pk}&tvarka=naujausios&decade=1950", True),
    ]


def test_a_phone_folds_the_filters_behind_a_button(member_client):
    content = member_client.get(reverse("photos:gallery")).content.decode()

    assert '<form class="filters" id="filters" method="get"' in content
    assert re.search(
        r'<button class="button button--quiet filters-toggle" type="button"'
        r' aria-controls="filters" aria-expanded="false">\s*Filtrai',
        content,
    )


def test_a_filter_in_use_keeps_the_phone_filters_open(member_client):
    place = PlaceFactory(name="Šilai")

    content = member_client.get(
        reverse("photos:gallery"), {"place": place.pk}
    ).content.decode()

    assert '<form class="filters" id="filters" data-in-use method="get"' in content
    assert 'aria-expanded="true"' in content


@pytest.mark.parametrize("key", ["decade", "person", "rinkinys"])
def test_the_period_a_person_or_a_collection_leaves_the_filters_folded(
    member_client, key
):
    # each shows as chosen in its own list: the decade strip, or the names
    ona = PersonFactory(name="Ona")
    photo = PhotoFactory(number=1, year=1952)
    photo.people.add(ona)
    classmates = Collection.objects.create(name="Klasiokai")
    photo.collections.add(classmates)
    value = {"decade": "1950", "person": ona.pk, "rinkinys": classmates.pk}[key]

    content = member_client.get(reverse("photos:gallery"), {key: value}).content
    assert "data-in-use" not in content.decode()


def test_all_is_current_when_the_filters_are_invalid(member_client):
    PhotoFactory(number=1, year=1952)

    response = member_client.get(
        reverse("photos:gallery"), {"decade": "1950", "person": "99999"}
    )

    # the gallery then shows every photo, as "Visi" says
    assert [current for _, _, current in strip(response)] == [True, False, False]


def test_the_decade_strip_keeps_every_value_of_a_repeated_key(member_client):
    PhotoFactory(number=1, year=1952)

    response = member_client.get(reverse("photos:gallery") + "?x=1&x=2&paieska=")

    assert strip(response)[1] == ("1950-ieji", "/?x=1&x=2&decade=1950", False)
