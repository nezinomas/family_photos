"""The back button on a photo returns to where the member came from: the gallery at
the same spot with the same filters, or a person's page."""

import html
import re
from urllib.parse import quote

import pytest
from django.urls import reverse

from .factories import PersonFactory, PhotoFactory, TagFactory

pytestmark = pytest.mark.django_db


def hrefs(content: str, pattern: str) -> list[str]:
    return [
        html.unescape(href)
        for href in re.findall(rf'{pattern}[^>]*href="([^"]*)"', content)
    ]


def back_href(content: str) -> str:
    """The one way back: a labelled button, "← Atgal"."""
    (href,) = re.findall(
        r'<a class="button button--quiet back" href="([^"]*)">'
        r'<span aria-hidden="true">←</span> Atgal</a>',
        content,
    )
    return html.unescape(href)


def get(client, url: str) -> str:
    return client.get(url).content.decode()


def test_a_gallery_tile_carries_the_gallery_with_its_filters_and_spot(member_client):
    PhotoFactory(number=12, year=1975)

    content = get(member_client, "/?decade=1970&page=1")

    assert 'id="nuotrauka-12"' in content
    assert hrefs(content, r'class="tile__link"') == [
        "/nuotrauka/12/?next=" + quote("/?decade=1970&page=1#nuotrauka-12", safe="")
    ]


def test_a_person_page_tile_carries_the_person_page(member_client):
    person = PersonFactory()
    TagFactory(photo=PhotoFactory(number=12), person=person)

    content = get(member_client, reverse("photos:person", args=[person.pk]))

    assert hrefs(content, r'class="tile__link"') == [
        "/nuotrauka/12/?next=" + quote(f"/asmuo/{person.pk}/#nuotrauka-12", safe="")
    ]


def test_back_returns_to_the_page_the_photo_was_opened_from(member_client):
    PhotoFactory(number=12)

    content = get(
        member_client, "/nuotrauka/12/?next=" + quote("/?place=3#nuotrauka-12")
    )

    assert back_href(content) == "/?place=3#nuotrauka-12"


def test_back_without_a_return_goes_to_the_gallery(member_client):
    PhotoFactory(number=12)

    assert back_href(get(member_client, "/nuotrauka/12/")) == "/"


@pytest.mark.parametrize(
    "target",
    [
        "https://example.com/",
        "//example.com/",
        "/\\example.com/",
        "/\t/example.com/",
        "example.com",
        "javascript:alert(1)",
    ],
)
def test_back_never_leaves_the_site(member_client, target):
    PhotoFactory(number=12)

    content = get(member_client, "/nuotrauka/12/?next=" + quote(target, safe=""))

    assert back_href(content) == "/"
    assert "example.com" not in content
    assert "javascript:" not in content


def test_stepping_and_editing_keep_the_return(member_client):
    for number in (3, 12, 20):
        PhotoFactory(number=number)
    keep = "?next=" + quote("/?page=2#nuotrauka-12", safe="")

    content = get(member_client, "/nuotrauka/12/" + keep)

    toward = "?next=" + quote("/?page=2#nuotrauka-", safe="")
    assert hrefs(content, 'rel="prev"') == ["/nuotrauka/3/" + toward + "3"]
    assert hrefs(content, 'rel="next"') == ["/nuotrauka/20/" + toward + "20"]
    assert "/nuotrauka/12/keisti/" + keep in hrefs(content, 'class="button"')


def test_the_edit_page_goes_back_and_cancels_to_the_photo(member_client):
    PhotoFactory(number=12)
    keep = "?next=" + quote("/?page=2", safe="")

    content = get(member_client, "/nuotrauka/12/keisti/" + keep)

    assert back_href(content) == "/nuotrauka/12/" + keep
    assert hrefs(content, r'class="button button--quiet"') == ["/nuotrauka/12/" + keep]


def test_the_edit_page_without_a_return_goes_back_to_the_photo(member_client):
    PhotoFactory(number=12)

    assert back_href(get(member_client, "/nuotrauka/12/keisti/")) == "/nuotrauka/12/"


def test_a_saved_edit_returns_to_the_photo_keeping_the_return(member_client):
    PhotoFactory(number=12)
    keep = "?next=" + quote("/?page=2", safe="")
    data = {"tags-TOTAL_FORMS": 0, "tags-INITIAL_FORMS": 0, "description": "Vasara"}

    response = member_client.post("/nuotrauka/12/keisti/" + keep, data)

    assert response.status_code == 302
    assert response.url == "/nuotrauka/12/" + keep


def test_a_comment_returns_to_the_photo_keeping_the_return(member_client):
    PhotoFactory(number=12)
    keep = "?next=" + quote("/?page=2", safe="")

    content = get(member_client, "/nuotrauka/12/" + keep)
    (action,) = re.findall(r'action="(/nuotrauka/12/komentaras/[^"]*)"', content)
    response = member_client.post(html.unescape(action), {"text": "Tai teta"})

    assert response.url == "/nuotrauka/12/" + keep + "#komentarai"
