import re

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from .factories import PersonFactory, PhotoFactory, PlaceFactory

pytestmark = pytest.mark.django_db


def shown(response) -> list[int]:
    return [
        int(n)
        for n in re.findall(r'href="/nuotrauka/(\d+)/"', response.content.decode())
    ]


def test_members_see_only_published_photos(member_client):
    PhotoFactory(number=1)
    PhotoFactory(number=2, published=False)

    assert shown(member_client.get(reverse("photos:gallery"))) == [1]


def test_staff_see_unpublished_photos_too(staff_client):
    PhotoFactory(number=1)
    PhotoFactory(number=2, published=False)

    assert shown(staff_client.get(reverse("photos:gallery"))) == [1, 2]


@pytest.mark.parametrize(
    "query, expected",
    [
        ({}, [1, 2, 3, 4]),
        ({"decade": "1950"}, [1, 2]),
        ({"decade": "1960"}, [3]),
        ({"decade": "be-datos"}, [4]),
        ({"person": "ona"}, [2, 3]),
        ({"place": "kaunas"}, [1, 3]),
        ({"decade": "1950", "person": "ona"}, [2]),
    ],
)
def test_filters_narrow_the_gallery(member_client, query, expected):
    ona = PersonFactory(name="Ona")
    kaunas = PlaceFactory(name="Kaunas")
    PhotoFactory(number=1, year=1950, place=kaunas)
    PhotoFactory(number=2, year=1959).people.add(ona)
    PhotoFactory(number=3, year=1961, place=kaunas).people.add(ona)
    PhotoFactory(number=4)
    ids = {"ona": ona.pk, "kaunas": kaunas.pk}
    query = {k: ids.get(v, v) for k, v in query.items()}

    assert shown(member_client.get(reverse("photos:gallery"), query)) == expected


def test_decade_choices_come_from_the_photos(member_client):
    PhotoFactory(number=1, year=1938)
    PhotoFactory(number=2, year=1972)
    PhotoFactory(number=3, year=1990, published=False)

    content = member_client.get(reverse("photos:gallery")).content.decode()

    assert re.findall(r'<option value="(\d{4}|be-datos)"', content) == [
        "1930",
        "1970",
        "be-datos",
    ]


def test_a_bad_filter_shows_everything(member_client):
    PhotoFactory(number=1, year=1950)

    response = member_client.get(reverse("photos:gallery"), {"decade": "x"})

    assert shown(response) == [1]


def test_a_back_without_front_shows_its_back(member_client):
    PhotoFactory(number=1, front="", front_thumb="", front_web="")

    content = member_client.get(reverse("photos:gallery")).content.decode()

    assert 'src="/media/photos/0001/back_thumb.jpg"' in content


def test_gallery_queries_do_not_grow_with_photos(member_client):
    def count(photos: int) -> int:
        for _ in range(photos):
            PhotoFactory(year=1950)
        with CaptureQueriesContext(connection) as queries:
            member_client.get(reverse("photos:gallery"))
        return len(queries)

    assert count(2) == count(2)
