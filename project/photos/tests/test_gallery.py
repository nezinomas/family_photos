import re

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from .. import views
from .factories import PersonFactory, PhotoFactory, PlaceFactory

pytestmark = pytest.mark.django_db


def shown(response) -> list[int]:
    return [
        int(n)
        for n in re.findall(
            r'class="tile__link" href="/nuotrauka/(\d+)/', response.content.decode()
        )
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


def test_a_thumbnail_is_the_thumb_copy_with_its_size(member_client):
    PhotoFactory(number=1, web_width=1600, web_height=1200)

    content = member_client.get(reverse("photos:gallery")).content.decode()
    tile = re.search(r"<img[^>]*>", content).group()

    assert 'src="/media/photos/0001/front_thumb.jpg"' in tile
    assert 'width="1600" height="1200"' in tile
    assert 'decoding="async"' in tile


def test_only_tiles_after_the_first_twelve_load_lazily(member_client):
    for number in range(1, 15):
        PhotoFactory(number=number)

    content = member_client.get(reverse("photos:gallery")).content.decode()
    lazy = ['loading="lazy"' in tile for tile in re.findall(r"<img[^>]*>", content)]

    assert lazy == [False] * 12 + [True] * 2
    assert content.count('fetchpriority="high"') == 1


def test_a_photo_with_a_back_carries_the_writing_marker(member_client):
    PhotoFactory(number=1)
    PhotoFactory(number=2, back="", back_web="", back_thumb="")

    content = member_client.get(reverse("photos:gallery")).content.decode()

    assert content.count("tile--writing") == 1


def test_photos_are_grouped_by_decade_undated_last(member_client):
    PhotoFactory(number=1, year=None)
    PhotoFactory(number=2, year=1962)
    PhotoFactory(number=3, year=1955)

    content = member_client.get(reverse("photos:gallery")).content.decode()
    headings = re.findall(r'<h2 class="decade__title">([^<]+)<', content)

    assert shown(member_client.get(reverse("photos:gallery"))) == [3, 2, 1]
    assert [heading.strip() for heading in headings] == ["1950", "1960", "Be metų"]


def test_the_undated_group_counts_all_its_photos(member_client, monkeypatch):
    monkeypatch.setattr(views, "PAGE_SIZE", 2)
    for number in (1, 2, 3):
        PhotoFactory(number=number, year=None)
    PhotoFactory(number=4, year=1955)

    content = member_client.get(reverse("photos:gallery")).content.decode()

    assert re.search(
        r'<h2 class="decade__title">Be metų <span class="decade__count">3</span></h2>',
        content,
    )
    assert content.count("decade__count") == 1


@pytest.mark.parametrize(
    "year, precision, place, caption",
    [
        (1965, "about", "Kaunas", "apie 1965 · Kaunas"),
        (1960, "decade", None, "1960-ieji"),
        (None, "exact", "Kaunas", "Kaunas"),
        (None, "exact", None, "0004"),
    ],
)
def test_a_caption_is_year_and_place(member_client, year, precision, place, caption):
    PhotoFactory(
        number=4,
        year=year,
        year_precision=precision,
        place=PlaceFactory(name=place) if place else None,
    )

    content = member_client.get(reverse("photos:gallery")).content.decode()

    assert re.search(rf'<span class="tile__caption">{caption}</span>', content)


def test_decade_groups_do_not_add_queries(member_client):
    def count(years: list) -> int:
        for year in years:
            PhotoFactory(year=year, place=PlaceFactory(name=f"Vieta {year}"))
        with CaptureQueriesContext(connection) as queries:
            member_client.get(reverse("photos:gallery"))
        return len(queries)

    assert count([1950, None]) == count([1930, 1960, 1970, None])
