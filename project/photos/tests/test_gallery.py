import json
import re
from datetime import UTC, datetime

import pytest
from django.db import connection
from django.http import QueryDict
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from .. import query
from ..forms import GalleryFilterForm
from ..models import Photo
from ..services.gallery import _address
from .factories import CommentFactory, PersonFactory, PhotoFactory, PlaceFactory
from .helpers import tiles as tile_numbers

pytestmark = pytest.mark.django_db


def shown(response) -> list[int]:
    return tile_numbers(response.content.decode())


def test_members_see_only_published_photos(member_client):
    PhotoFactory(number=1)
    PhotoFactory(number=2, published=False)

    assert shown(member_client.get(reverse("photos:gallery"))) == [1]


def test_staff_see_unpublished_photos_too(staff_client):
    PhotoFactory(number=1)
    PhotoFactory(number=2, published=False)

    assert shown(staff_client.get(reverse("photos:gallery"))) == [1, 2]


@pytest.mark.parametrize(
    ("query", "expected"),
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
    def count(numbers: range) -> int:
        for number in numbers:
            PhotoFactory(
                number=number, year=1950, place=PlaceFactory(name=f"V{number}")
            )
        with CaptureQueriesContext(connection) as queries:
            member_client.get(reverse("photos:gallery"))
        return len(queries)

    two = count(range(1, 3))
    six = count(range(3, 7))

    assert two == six


def test_a_thumbnail_is_the_thumb_copy_with_its_size(member_client):
    PhotoFactory(number=1, web_width=1600, web_height=1200)

    content = member_client.get(reverse("photos:gallery")).content.decode()
    tile = re.search(r"<img[^>]*>", content).group()

    assert 'src="/media/photos/0001/front_thumb.jpg"' in tile
    assert 'width="1600" height="1200"' in tile
    assert 'decoding="async"' in tile


def test_a_tile_is_shaped_like_its_photo(member_client):
    PhotoFactory(number=1, web_width=1600, web_height=1200)
    PhotoFactory(number=2, web_width=1200, web_height=1600)
    PhotoFactory(number=3, web_width=1200, web_height=1200)

    content = member_client.get(reverse("photos:gallery")).content.decode()

    shapes = re.findall(r'<li id="nuotrauka-(\d)" class="tile([^"]*)"', content)
    assert sorted(shapes) == [
        ("1", " tile--landscape tile--writing"),
        ("2", " tile--portrait tile--writing"),
        ("3", " tile--writing"),
    ]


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


def test_the_undated_group_counts_all_its_photos(member_client, settings):
    settings.GALLERY_PAGE_SIZE = 2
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
    ("year", "precision", "place", "caption"),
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


def tiles(client, query) -> list[int]:
    return shown(client.get(reverse("photos:gallery"), query))


def more(client, query):
    return client.get(reverse("photos:gallery"), query, headers={"HX-Request": "true"})


def headings(response) -> list[str]:
    return [
        heading.strip()
        for heading in re.findall(
            r'<h2 class="decade__title">([^<]+)<', response.content.decode()
        )
    ]


def test_only_with_writing_lists_photos_with_a_back(member_client):
    PhotoFactory(number=1)
    PhotoFactory(number=2, back="", back_web="", back_thumb="")

    assert tiles(member_client, {"uzrasas": "1"}) == [1]


def test_search_finds_a_place_or_a_person(member_client):
    PhotoFactory(number=1, place=PlaceFactory(name="Kaunas"))
    photo = PhotoFactory(number=2, place=PlaceFactory(name="Vilnius"))
    photo.people.add(PersonFactory(name="Ona Kaunienė"), PersonFactory(name="Kaunė"))
    PhotoFactory(number=3)

    assert tiles(member_client, {"paieska": "kaun"}) == [1, 2]
    assert tiles(member_client, {"paieska": "ona"}) == [2]
    assert tiles(member_client, {"paieska": "  "}) == [1, 2, 3]


def test_search_does_not_add_queries(member_client):
    def count(photos: int) -> int:
        for n in range(photos):
            PhotoFactory(place=PlaceFactory(name=f"Kaunas {n}")).people.add(
                PersonFactory(name=f"Kaunas {n}")
            )
        with CaptureQueriesContext(connection) as queries:
            member_client.get(reverse("photos:gallery"), {"paieska": "kaunas"})
        return len(queries)

    assert count(2) == count(4)


def test_the_filters_offer_search_writing_and_order(member_client):
    content = member_client.get(reverse("photos:gallery")).content.decode()

    assert "Paieška" in content
    assert "Tik su užrašu" in content
    assert "Naujausios pirma" in content


@pytest.fixture
def two_a_page(settings):
    settings.GALLERY_PAGE_SIZE = 2


def test_newest_first_puts_later_decades_first_undated_last(member_client):
    PhotoFactory(number=1, year=None)
    PhotoFactory(number=2, year=1955)
    PhotoFactory(number=3, year=1981)
    PhotoFactory(number=4, year=1952)
    PhotoFactory(number=5, year=1955)

    response = member_client.get(reverse("photos:gallery"), {"tvarka": "naujausios"})

    assert shown(response) == [3, 2, 5, 4, 1]
    assert headings(response) == ["1980", "1950", "Be metų"]
    assert "Seniausios pirma" in response.content.decode()


def test_the_photo_page_steps_through_newest_first(member_client):
    PhotoFactory(number=1, year=None)
    PhotoFactory(number=2, year=1955)
    PhotoFactory(number=3, year=1981)

    content = member_client.get("/nuotrauka/3/?tvarka=naujausios").content.decode()

    assert 'rel="prev"' not in content
    assert re.search(r'rel="next" href="/nuotrauka/2/\?tvarka=naujausios"', content)
    content = member_client.get("/nuotrauka/2/?tvarka=naujausios").content.decode()
    assert re.search(r'rel="prev" href="/nuotrauka/3/\?tvarka=naujausios"', content)
    assert re.search(r'rel="next" href="/nuotrauka/1/\?tvarka=naujausios"', content)


def test_a_tile_carries_the_order_to_its_photo(member_client):
    PhotoFactory(number=1)

    content = member_client.get(
        reverse("photos:gallery"), {"tvarka": "naujausios"}
    ).content.decode()

    assert 'href="/nuotrauka/1/?tvarka=naujausios&amp;next=' in content


def test_the_next_page_comes_alone_with_its_filter_and_order(member_client, two_a_page):
    PhotoFactory(number=1, year=1950, place=PlaceFactory(name="<b>x</b>"))
    PhotoFactory(number=2, year=1951)
    PhotoFactory(number=3, year=1952)
    PhotoFactory(number=4, year=1981)
    PhotoFactory(number=5, year=1960, back="", back_web="", back_thumb="")

    response = more(
        member_client, {"uzrasas": "1", "tvarka": "naujausios", "page": "2"}
    )
    content = response.content.decode()

    assert shown(response) == [2, 1]
    assert "<html" not in content
    assert 'class="filters"' not in content
    # page 1 ended in the 1950s: no second heading for them
    assert headings(response) == []
    assert "&lt;b&gt;x&lt;/b&gt;" in content
    assert "<b>x</b>" not in content
    assert response["HX-Replace-Url"] == "/?uzrasas=1&tvarka=naujausios&iki=2"
    assert "HX-Request" in response["Vary"]


def test_a_next_page_opening_a_decade_has_its_heading(member_client, two_a_page):
    for number, year in ((1, 1950), (2, 1951), (3, 1960)):
        PhotoFactory(number=number, year=year)

    response = more(member_client, {"page": "2"})

    assert headings(response) == ["1960"]


def test_a_next_page_costs_the_same_for_2_photos_as_for_6(member_client, settings):
    def count(per_page: int) -> int:
        settings.GALLERY_PAGE_SIZE = per_page
        Photo.objects.all().delete()
        for n in range(per_page * 2 + 1):
            PhotoFactory(year=1950 + n, place=PlaceFactory(name=f"Vieta {n}"))
        with CaptureQueriesContext(connection) as queries:
            more(member_client, {"page": "2"})
        return len(queries)

    assert count(2) == count(6)


def test_a_page_with_more_after_it_ends_in_a_link_that_loads_them(
    member_client, two_a_page
):
    for number in range(1, 6):
        PhotoFactory(number=number)

    content = more(member_client, {"place": "", "page": "2"}).content.decode()

    (sentinel,) = re.findall(r"<a [^>]*hx-get[^>]*>", content)
    assert 'href="?place=&amp;page=3"' in sentinel
    assert 'hx-get="?place=&amp;page=3"' in sentinel
    assert 'hx-trigger="revealed"' in sentinel
    assert 'hx-swap="outerHTML"' in sentinel


def test_the_last_page_has_no_link_for_more(member_client, two_a_page):
    for number in range(1, 5):
        PhotoFactory(number=number)

    content = more(member_client, {"page": "2"}).content.decode()

    assert "hx-get" not in content
    assert 'rel="next"' not in content


def test_pages_loaded_so_far_come_back_together(member_client, two_a_page):
    for number in range(1, 8):
        PhotoFactory(number=number)

    response = member_client.get(reverse("photos:gallery"), {"iki": "3"})

    assert shown(response) == [1, 2, 3, 4, 5, 6]
    assert 'hx-get="?page=4"' in response.content.decode()


def test_pages_loaded_so_far_are_capped_at_ten(member_client, settings):
    settings.GALLERY_PAGE_SIZE = 1
    for number in range(1, 14):
        PhotoFactory(number=number)

    response = member_client.get(reverse("photos:gallery"), {"iki": "12"})

    assert shown(response) == list(range(3, 13))
    assert 'rel="prev" href="?page=2"' in response.content.decode()


def test_an_ended_session_sends_the_scroll_to_log_in(client):
    response = client.get(
        reverse("photos:gallery"),
        {"decade": "1950", "page": "2"},
        headers={
            "HX-Request": "true",
            "HX-Current-URL": "http://testserver/?decade=1950&iki=1",
        },
    )

    assert response.status_code == 200
    assert response.content == b""
    assert response["HX-Redirect"] == (
        reverse("users:login") + "?next=/%3Fdecade%3D1950%26iki%3D1"
    )


def test_another_sites_current_url_is_not_a_return(client):
    response = client.get(
        reverse("photos:gallery"),
        headers={"HX-Request": "true", "HX-Current-URL": "https://evil.example/x"},
    )

    assert response["HX-Redirect"] == reverse("users:login") + "?next=/"


def test_htmx_is_locked_down_for_the_csp(member_client):
    content = member_client.get(reverse("photos:gallery")).content.decode()
    (config,) = re.findall(r"<meta name=\"htmx-config\" content='([^']*)'>", content)

    assert json.loads(config) == {
        "includeIndicatorStyles": False,
        "allowEval": False,
        "allowScriptTags": False,
        "historyCacheSize": 0,
        "historyRestoreAsHxRequest": False,
        "refreshOnHistoryMiss": True,
        "selfRequestsOnly": True,
    }
    assert re.search(r'<script src="/static/js/vendor/htmx\.min\.js" defer>', content)
    assert "hx-on" not in content
    assert "hx-boost" not in content


def test_a_whole_page_opens_with_its_decade_heading(member_client, two_a_page):
    for number, year in ((1, 1950), (2, 1951), (3, 1952)):
        PhotoFactory(number=number, year=year)

    response = member_client.get(reverse("photos:gallery"), {"page": "2"})

    assert headings(response) == ["1950"]


def test_a_search_longer_than_any_name_is_cut_not_ignored(member_client):
    PhotoFactory(number=1, place=PlaceFactory(name="K" * 160))
    PhotoFactory(number=2)

    assert tiles(member_client, {"paieska": "K" * 200}) == [1]


def test_clearing_the_filters_keeps_the_order(member_client):
    PhotoFactory(number=1)

    content = member_client.get(
        reverse("photos:gallery"), {"tvarka": "naujausios", "uzrasas": "1"}
    ).content.decode()
    alone = member_client.get(
        reverse("photos:gallery"), {"tvarka": "naujausios"}
    ).content.decode()

    assert 'filters__reset" href="/?tvarka=naujausios"' in content
    assert "filters__reset" not in alone


def test_clear_is_a_quiet_button_beside_show(member_client):
    content = member_client.get(
        reverse("photos:gallery"), {"paieska": "Ona"}
    ).content.decode()

    assert 'class="button button--quiet filters__reset"' in content


def test_an_empty_submitted_form_offers_no_clear(member_client):
    PhotoFactory(number=1)
    empty = {"paieska": "", "decade": "", "person": "", "place": ""}

    content = member_client.get(reverse("photos:gallery"), empty).content.decode()

    assert "filters__reset" not in content


@pytest.mark.mariadb
def test_search_ignores_the_case_of_lithuanian_letters(member_client):
    PhotoFactory(number=1, place=PlaceFactory(name="Šiauliai"))
    PhotoFactory(number=2)

    assert tiles(member_client, {"paieska": "šiaul"}) == [1]


def test_search_finds_words_in_a_comment_or_the_description(member_client):
    CommentFactory(photo=PhotoFactory(number=1), text="Čia senelio sodyba")
    PhotoFactory(number=2, description="Vestuvės prie sodybos")
    PhotoFactory(number=3)

    assert tiles(member_client, {"paieska": "sodyb"}) == [1, 2]


def test_a_comment_match_does_not_show_a_hidden_photo(member_client):
    hidden = PhotoFactory(number=1, hidden_at=datetime(2026, 12, 1, tzinfo=UTC))
    CommentFactory(photo=hidden, text="sodyba")
    CommentFactory(photo=PhotoFactory(number=2, published=False), text="sodyba")

    assert tiles(member_client, {"paieska": "sodyba"}) == []


def test_a_page_gone_since_the_scroll_began_appends_nothing(member_client, two_a_page):
    for number in range(1, 4):
        PhotoFactory(number=number)

    response = more(member_client, {"page": "3"})

    assert response.status_code == 204


@pytest.mark.parametrize("loaded", ["0", "-3", "x"])
def test_a_bad_number_of_pages_loaded_starts_at_the_first(
    member_client, two_a_page, loaded
):
    for number in range(1, 6):
        PhotoFactory(number=number)

    assert tiles(member_client, {"iki": loaded}) == [1, 2]


def test_a_comment_keeps_the_order_for_the_next_photo(member_client):
    PhotoFactory(number=1)

    content = member_client.get("/nuotrauka/1/?tvarka=naujausios").content.decode()

    assert 'action="/nuotrauka/1/komentaras/?tvarka=naujausios"' in content


def test_the_filter_form_reads_the_keys_its_page_sends():
    sent = {query.DECADE, query.PERSON, query.PLACE, query.COLLECTION}
    sent |= {query.SEARCH, query.WRITING}

    assert set(GalleryFilterForm.base_fields) == sent


def test_the_search_box_takes_a_place_name_whole(member_client):
    content = member_client.get(reverse("photos:gallery")).content.decode()

    assert re.search(
        r'<input type="search" name="paieska"[^>]* maxlength="160">', content
    )


def test_an_address_key_given_again_takes_the_new_value():
    query = QueryDict("decade=1950&iki=2")

    assert _address("/", query, {"iki": 3}) == "/?decade=1950&iki=3"
