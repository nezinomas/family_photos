import re

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from .factories import BatchFactory, CommentFactory, PhotoFactory, PlaceFactory
from .helpers import tiles

pytestmark = pytest.mark.django_db


def listed(response) -> list[int]:
    return [int(photo["number"]) for photo in response.json()["photos"]]


def gallery_numbers(client, query: dict) -> list[int]:
    """Every page of the gallery for this query, put together."""
    numbers, page = [], 1
    while True:
        content = client.get(reverse("photos:gallery"), query | {"page": page})
        numbers += tiles(content.text)
        if 'rel="next"' not in content.text:
            return numbers
        page += 1


@pytest.mark.parametrize("order", [{}, {"tvarka": "naujausios"}])
def test_the_list_is_the_gallery_pages_put_together(member_client, order, settings):
    settings.GALLERY_PAGE_SIZE = 2
    PhotoFactory(number=1)
    for year in range(1900, 1903):
        PhotoFactory(year=year)
    PhotoFactory(number=500, year=1980)

    response = member_client.get(reverse("photos:viewer"), order)

    numbers = listed(response)
    assert len(numbers) == 5
    assert numbers == gallery_numbers(member_client, order)
    assert numbers[-1] == 1


def test_the_list_follows_the_filter_and_search_and_ignores_the_page(
    member_client, settings
):
    kaunas = PlaceFactory(name="Kaunas")
    PhotoFactory(number=1, place=kaunas)
    PhotoFactory(number=2, place=kaunas, back="", back_web="", back_thumb="")
    PhotoFactory(number=3)
    CommentFactory(photo=PhotoFactory(number=4), text="Kaune prie upės")
    settings.GALLERY_PAGE_SIZE = 2
    for _ in range(2):
        PhotoFactory(place=kaunas, year=1950)

    response = member_client.get(
        reverse("photos:viewer"), {"uzrasas": "1", "paieska": "kaun", "page": "2"}
    )

    numbers = listed(response)
    assert len(numbers) == 4
    assert [n in numbers for n in (1, 2, 3, 4)] == [True, False, False, True]


@pytest.mark.parametrize(
    "unseen",
    [
        {"hidden_at": "2026-12-01T10:00:00Z"},
        {"published": False},
    ],
    ids=["hidden", "unpublished"],
)
def test_a_photo_members_may_not_see_is_not_listed(member_client, unseen):
    PhotoFactory(number=1)
    if "published" in unseen:
        PhotoFactory(number=2, batch=BatchFactory(number=2), **unseen)
    else:
        PhotoFactory(number=2, **unseen)

    assert listed(member_client.get(reverse("photos:viewer"))) == [1]


def test_a_visitor_is_sent_to_log_in_with_the_whole_query(client):
    response = client.get(reverse("photos:viewer"), {"decade": "1950", "rodyti": "7"})

    assert response.status_code == 302
    assert response["Location"] == (
        reverse("users:login") + "?next=/perziura-ekrane/%3Fdecade%3D1950%26rodyti%3D7"
    )


def test_an_entry_names_its_copies_through_media_and_its_page(member_client):
    PhotoFactory(number=7, year=1958, place=PlaceFactory(name="Kaunas"))
    PhotoFactory(number=8, back="", back_web="", back_thumb="")

    photos = member_client.get(reverse("photos:viewer"), {"tvarka": "naujausios"})
    seven, eight = photos.json()["photos"]

    assert seven == {
        "number": "0007",
        "label": "1958 · Kaunas",
        "front": "/media/photos/0007/front_web.jpg",
        "back": "/media/photos/0007/back_web.jpg",
        "page": "/nuotrauka/7/?tvarka=naujausios",
    }
    assert "back" not in eight
    assert eight["page"] == "/nuotrauka/8/?tvarka=naujausios"


def test_the_list_is_never_cached(member_client):
    response = member_client.get(reverse("photos:viewer"))

    assert response["Cache-Control"] == "private, no-store"


def test_the_list_queries_do_not_grow_with_photos(member_client):
    def count(photos: int) -> int:
        for _ in range(photos):
            PhotoFactory(year=1950, place=PlaceFactory(name=f"Vieta {_}"))
        with CaptureQueriesContext(connection) as queries:
            member_client.get(reverse("photos:viewer"))
        return len(queries)

    assert count(2) == count(4)


def test_a_tile_has_its_link_and_a_separate_viewer_button(member_client):
    PhotoFactory(number=3)

    content = member_client.get(reverse("photos:gallery")).text

    assert 'class="tile__link" href="/nuotrauka/3/' in content
    button = re.search(r'<button[^>]*data-viewer-open="3"[^>]*>.*?</button>', content)
    assert button
    assert "Žiūrėti per visą ekraną" in button.group()
    assert "Peržiūrėti visas" in content
    assert 'data-position="%(n)s iš %(total)s"' in content
    assert 'src="/static/js/viewer.js"' in content


def test_the_viewer_carries_its_alt_text_and_its_failure_in_lithuanian(member_client):
    PhotoFactory(number=3)

    content = member_client.get(reverse("photos:gallery")).text

    assert 'data-alt="Nuotrauka %(label)s"' in content
    assert (
        'data-failed="Nuotraukų nepavyko įkelti. Patikrinkite ryšį ir bandykite dar kartą."'
        in content
    )


def test_view_all_shows_its_words_and_a_corner_keeps_them_for_screen_readers(
    member_client,
):
    PhotoFactory(number=3)

    content = member_client.get(reverse("photos:gallery")).text

    assert re.search(
        r'gallery-view-all"[^>]*>.*?<span>Peržiūrėti visas</span>', content
    )
    assert re.search(
        r'viewer-corner"[^>]*>.*?<span class="visually-hidden">Žiūrėti', content
    )


def test_the_photo_page_has_a_viewer_button(member_client):
    PhotoFactory(number=3)

    content = member_client.get(reverse("photos:photo", args=[3])).text

    button = re.search(r'<button[^>]*data-viewer-open="3"[^>]*>.*?</button>', content)
    assert button
    assert "Žiūrėti per visą ekraną" in button.group()
    assert 'src="/static/js/viewer.js"' in content


def test_the_gallery_ignores_the_shown_photo_in_its_links(member_client):
    PhotoFactory(number=3, year=1950)

    content = member_client.get(reverse("photos:gallery"), {"rodyti": "3"}).text

    # the viewer's own data-key-viewer names the key; nothing else carries it
    assert re.findall(r'[\w-]+="[^"]*rodyti[^"]*"', content) == [
        'data-key-viewer="rodyti"'
    ]
    assert "Išvalyti" not in content
