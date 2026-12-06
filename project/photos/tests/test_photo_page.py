import re
from datetime import datetime, timezone

import pytest
from django.urls import reverse

from ..models import Comment, Person, Place
from .factories import CommentFactory, PersonFactory, PhotoFactory, PlaceFactory

pytestmark = pytest.mark.django_db


def page(client, number) -> str:
    return client.get(reverse("photos:photo", args=[number])).content.decode()


def test_the_photo_flips_to_its_back(member_client):
    PhotoFactory(number=12)

    content = page(member_client, 12)

    assert re.search(
        r'<button[^>]*class="flip__card"[^>]*aria-pressed="false"', content
    )
    assert re.search(
        r'class="flip__face flip__face--back"[^>]*src="/media/photos/0012/back_web.jpg"',
        content,
    )


def test_a_photo_without_a_back_does_not_flip(member_client):
    PhotoFactory(number=12, back="", back_web="", back_thumb="")

    content = page(member_client, 12)

    assert "flip__card" not in content
    assert "Nugarėlė nenuskenuota" in content


def test_the_transcription_sits_below_the_photo(member_client):
    PhotoFactory(number=12, transcription="Mielai Onutei 1956 m.")

    content = page(member_client, 12)

    assert re.search(
        r'class="transcription"[^>]*>\s*<h2[^>]*>[^<]*</h2>\s*<p>Mielai Onutei 1956 m.</p>',
        content,
    )


@pytest.mark.parametrize(
    "year, approximate, label",
    [(1956, False, "1956"), (1956, True, "apie 1956"), (None, False, "Be datos")],
)
def test_the_year_reads_as_written(member_client, year, approximate, label):
    PhotoFactory(number=12, year=year, year_approximate=approximate)

    assert re.search(rf'class="facts__year">{label}<', page(member_client, 12))


def test_an_unpublished_photo_is_hidden_from_members(member_client):
    PhotoFactory(number=12, published=False)

    response = member_client.get(reverse("photos:photo", args=[12]))

    assert response.status_code == 404


def test_a_hidden_photo_is_skipped_by_members_and_seen_by_staff(member_client, staff):
    for number in (3, 12):
        PhotoFactory(number=number)
    PhotoFactory(number=8, hidden_at=datetime(2026, 12, 1, tzinfo=timezone.utc))

    content = page(member_client, 12)
    member_client.force_login(staff)

    assert re.search(r'rel="prev" href="/nuotrauka/3/"', content)
    assert member_client.get(reverse("photos:photo", args=[8])).status_code == 200


def test_neighbours_link_to_the_previous_and_next_photo(member_client):
    for number in (3, 12, 20):
        PhotoFactory(number=number)
    PhotoFactory(number=15, published=False)

    content = page(member_client, 12)

    assert re.search(r'rel="prev" href="/nuotrauka/3/"', content)
    assert re.search(r'rel="next" href="/nuotrauka/20/"', content)


def test_an_edit_saves_year_place_and_people(member_client):
    PersonFactory(name="Ona")
    photo = PhotoFactory(number=12)

    response = member_client.post(
        reverse("photos:photo_edit", args=[12]),
        {
            "year": "1956",
            "year_approximate": "on",
            "place_name": "  Kaunas ",
            "people_names": "Ona, Jonas  Jonaitis,, ona",
            "transcription": "Mielai Onutei",
        },
    )

    photo.refresh_from_db()
    assert response.url == reverse("photos:photo", args=[12])
    assert (photo.year, photo.year_approximate, photo.place.name) == (
        1956,
        True,
        "Kaunas",
    )
    assert sorted(photo.people.values_list("name", flat=True)) == [
        "Jonas Jonaitis",
        "Ona",
    ]
    assert photo.transcription == "Mielai Onutei"


def test_an_edit_can_clear_year_and_place(member_client):
    photo = PhotoFactory(number=12, year=1956, place=PlaceFactory())
    photo.people.add(PersonFactory())

    member_client.post(
        reverse("photos:photo_edit", args=[12]),
        {"year": "", "place_name": "", "people_names": "", "transcription": ""},
    )

    photo.refresh_from_db()
    assert (photo.year, photo.place, list(photo.people.all())) == (None, None, [])


@pytest.mark.parametrize("year", ["1838", "2200"])
def test_an_impossible_year_is_refused(member_client, year):
    PhotoFactory(number=12)

    response = member_client.post(
        reverse("photos:photo_edit", args=[12]), {"year": year}
    )

    assert (
        response.context["form"]
        .errors["year"][0]
        .startswith("Metai turi būti tarp 1839 ir")
    )


def test_the_edit_form_shows_current_names(member_client):
    photo = PhotoFactory(number=12, place=PlaceFactory(name="Kaunas"))
    photo.people.add(PersonFactory(name="Ona"), PersonFactory(name="Jonas"))

    content = member_client.get(
        reverse("photos:photo_edit", args=[12])
    ).content.decode()

    assert re.search(r'name="place_name"[^>]*value="Kaunas"', content)
    assert re.search(r'name="people_names"[^>]*value="Jonas, Ona"', content)


def test_a_comment_is_saved_with_its_author(member_client, member):
    PhotoFactory(number=12)

    response = member_client.post(
        reverse("photos:comment", args=[12]), {"text": "Čia senelis"}
    )

    comment = Comment.objects.get()
    assert response.url == reverse("photos:photo", args=[12]) + "#komentarai"
    assert (comment.text, comment.author) == ("Čia senelis", member)


def test_comments_show_their_author(member_client):
    CommentFactory(
        photo=PhotoFactory(number=12), text="Čia senelis", author__first_name="Ona"
    )

    assert re.search(r"Ona</span>.*?<p>Čia senelis</p>", page(member_client, 12), re.S)


def test_a_deactivated_members_comment_still_shows_with_their_name(member_client):
    CommentFactory(
        photo=PhotoFactory(number=12),
        text="Čia senelis",
        author__first_name="Ona",
        author__is_active=False,
    )

    assert re.search(r"Ona</span>.*?<p>Čia senelis</p>", page(member_client, 12), re.S)


def test_names_are_not_duplicated_by_spacing(member_client):
    PhotoFactory(number=12)

    member_client.post(
        reverse("photos:photo_edit", args=[12]),
        {"place_name": "Kaunas", "people_names": "Ona"},
    )
    member_client.post(
        reverse("photos:photo_edit", args=[12]),
        {"place_name": " kaunas", "people_names": " ona "},
    )

    assert (Place.objects.count(), Person.objects.count()) == (1, 1)


def test_neighbours_follow_the_gallery_order(member_client):
    PhotoFactory(number=1, year=1962)
    PhotoFactory(number=2, year=None)
    PhotoFactory(number=3, year=1955)
    PhotoFactory(number=4, year=1955)

    first, last = page(member_client, 3), page(member_client, 1)

    assert 'rel="prev"' not in first
    assert re.search(r'rel="next" href="/nuotrauka/4/"', first)
    assert re.search(r'rel="prev" href="/nuotrauka/4/"', last)
    assert re.search(r'rel="next" href="/nuotrauka/2/"', last)
