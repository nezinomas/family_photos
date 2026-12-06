import re
from datetime import datetime, timezone
from uuid import uuid4

import pytest
from django.db import connection
from django.http import QueryDict
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from ...users.tests.factories import UserFactory
from ..forms import PhotoForm
from ..models import Collection, Comment, Person, Photo, Place, Tag
from ..services.photo_details import PhotoDetails, PhotoDetailsSave
from .factories import (
    CommentFactory,
    PersonFactory,
    PhotoFactory,
    PlaceFactory,
    TagFactory,
)

pytestmark = pytest.mark.django_db


def page(client, number) -> str:
    return client.get(reverse("photos:photo", args=[number])).content.decode()


def edit(client, number, tags=(), **fields):
    """Post the edit form as a browser does: fields as typed, tags as (name,
    position note) rows, the photo's current tags counted as the initial rows."""
    opened = list(
        Tag.objects.filter(photo__number=number).values_list("person__name", flat=True)
    )
    data = {
        "tags-TOTAL_FORMS": len(tags),
        "tags-INITIAL_FORMS": len(opened),
        "tags_before": opened,
        **fields,
    }
    for i, (name, note) in enumerate(tags):
        data[f"tags-{i}-name"] = name
        data[f"tags-{i}-position_note"] = note
    return client.post(reverse("photos:photo_edit", args=[number]), data)


def tags_of(photo) -> list[tuple[str, str]]:
    return sorted(photo.tags.values_list("person__name", "position_note"))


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


def test_a_tag_shows_its_position_note_beside_the_name(member_client):
    TagFactory(
        photo=PhotoFactory(number=12),
        person__name="Ona",
        position_note="antra iš kairės",
    )

    assert re.search(
        r'>Ona</a>\s*<span class="tag__note">antra iš kairės</span>',
        page(member_client, 12),
    )


def test_the_description_shows_on_the_photo_page(member_client):
    PhotoFactory(number=12, description="Vestuvės sode")

    assert re.search(
        r'class="photo__description">Vestuvės sode<', page(member_client, 12)
    )


@pytest.mark.parametrize(
    ("year", "precision", "label"),
    [
        (1956, "exact", "1956"),
        (1956, "about", "apie 1956"),
        (1960, "decade", "1960-ieji"),
        (None, "exact", "Be metų"),
    ],
)
def test_the_year_reads_as_written(member_client, year, precision, label):
    PhotoFactory(number=12, year=year, year_precision=precision)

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
    hidden = member_client.get(reverse("photos:photo", args=[8])).content.decode()
    assert "Nuotrauka 0008</h1>" in hidden


def test_neighbours_link_to_the_previous_and_next_photo(member_client):
    for number in (3, 12, 20):
        PhotoFactory(number=number)
    PhotoFactory(number=15, published=False)

    content = page(member_client, 12)

    assert re.search(r'rel="prev" href="/nuotrauka/3/"', content)
    assert re.search(r'rel="next" href="/nuotrauka/20/"', content)


def test_an_edit_saves_year_place_people_and_description(member_client):
    PersonFactory(name="Ona")
    photo = PhotoFactory(number=12)

    response = edit(
        member_client,
        12,
        year="1956",
        year_precision="about",
        place_name="  Kaunas ",
        description="Vestuvės sode",
        tags=[
            ("Ona", "antra iš kairės"),
            ("Jonas  Jonaitis", ""),
            ("", ""),
            ("ona", "pirma"),
        ],
    )

    photo.refresh_from_db()
    assert response.url == reverse("photos:photo", args=[12])
    assert (photo.year, photo.year_precision, photo.place.name) == (
        1956,
        "about",
        "Kaunas",
    )
    assert photo.description == "Vestuvės sode"
    assert tags_of(photo) == [("Jonas Jonaitis", ""), ("Ona", "antra iš kairės")]


def test_an_edit_keeps_changed_tags_and_drops_removed_ones(member_client):
    photo = PhotoFactory(number=12)
    kept = TagFactory(photo=photo, person__name="Ona", position_note="kairėje")
    TagFactory(photo=photo, person__name="Jonas")

    edit(member_client, 12, tags=[("Ona", "dešinėje"), ("Petras", "")])

    assert tags_of(photo) == [("Ona", "dešinėje"), ("Petras", "")]
    assert Tag.objects.filter(pk=kept.pk).exists()


def test_a_stale_form_keeps_a_tag_another_member_added_meanwhile(member_client):
    photo = PhotoFactory(number=12)
    TagFactory(photo=photo, person__name="Ona")
    data = {
        "tags-TOTAL_FORMS": 1,
        "tags-INITIAL_FORMS": 1,
        "tags-0-name": "Ona",
        "tags_before": ["Ona"],
        "description": "Vestuvės",
    }
    # the form was opened showing only Ona; meanwhile another member tags Jonas
    TagFactory(photo=photo, person__name="Jonas")

    member_client.post(reverse("photos:photo_edit", args=[12]), data)

    assert tags_of(photo) == [("Jonas", ""), ("Ona", "")]


def test_the_edit_form_sends_the_people_it_opened_with(member_client):
    TagFactory(photo=PhotoFactory(number=12), person__name="Ona")

    content = member_client.get(reverse("photos:photo_edit", args=[12])).content
    assert b'<input type="hidden" name="tags_before" value="Ona">' in content


def test_an_edit_can_clear_year_and_place(member_client):
    photo = PhotoFactory(number=12, year=1956, place=PlaceFactory())
    TagFactory(photo=photo)

    edit(member_client, 12, year="", place_name="", description="")

    photo.refresh_from_db()
    assert (photo.year, photo.place, tags_of(photo)) == (None, None, [])


def test_a_decade_is_kept_as_its_first_year(member_client):
    photo = PhotoFactory(number=12)

    edit(member_client, 12, year="1965", year_precision="decade", description="")

    photo.refresh_from_db()
    assert (photo.year, photo.year_label) == (1960, "1960-ieji")


def test_a_decade_before_the_first_photos_is_refused(member_client):
    photo = PhotoFactory(number=12, year=1950)

    response = edit(
        member_client, 12, year="1839", year_precision="decade", description=""
    )

    photo.refresh_from_db()
    assert photo.year == 1950
    assert "Pirmosios nuotraukos padarytos po 1839 m." in response.content.decode()


def test_the_edit_form_has_no_transcription(member_client):
    PhotoFactory(number=12)

    content = member_client.get(
        reverse("photos:photo_edit", args=[12])
    ).content.decode()

    assert 'name="description"' in content
    assert "transcription" not in content


@pytest.mark.parametrize("year", ["1838", "2200"])
def test_an_impossible_year_is_refused(member_client, year):
    PhotoFactory(number=12)

    response = edit(member_client, 12, year=year)

    assert (
        response.context["form"]
        .errors["year"][0]
        .startswith("Metai turi būti tarp 1839 ir")
    )


def test_the_edit_form_shows_current_names(member_client):
    photo = PhotoFactory(number=12, place=PlaceFactory(name="Kaunas"))
    TagFactory(photo=photo, person__name="Ona", position_note="kairėje")

    content = member_client.get(
        reverse("photos:photo_edit", args=[12])
    ).content.decode()

    assert re.search(r'name="place_name"[^>]*value="Kaunas"', content)
    assert re.search(r'name="tags-0-name"[^>]*value="Ona"', content)
    assert re.search(r'name="tags-0-position_note"[^>]*value="kairėje"', content)
    assert 'name="tags-1-name"' in content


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

    edit(member_client, 12, place_name="Kaunas", tags=[("Ona", "")])
    edit(member_client, 12, place_name=" kaunas", tags=[(" ona ", "")])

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


def test_a_note_without_a_name_is_refused(member_client):
    PhotoFactory(number=12)

    response = edit(member_client, 12, tags=[("", "antra iš kairės")])

    assert response.context["form"].tags.errors[0]["name"] == [
        "Įrašykite, kas čia yra."
    ]


def test_a_pasted_accent_is_the_same_name_as_a_typed_one(member_client):
    photo = PhotoFactory(number=12)

    edit(member_client, 12, tags=[("Óna", ""), ("Óna", "")])

    assert tags_of(photo) == [("Óna", "")]


def test_name_suggestions_leave_out_names_seen_only_on_hidden_photos(member_client):
    PhotoFactory(number=12)
    TagFactory(photo=PhotoFactory(number=13), person__name="Ona")
    TagFactory(photo=PhotoFactory(number=14, published=False), person__name="Jonas")

    content = member_client.get(
        reverse("photos:photo_edit", args=[12])
    ).content.decode()

    assert '<option value="Ona">' in content
    assert "Jonas" not in content


def test_an_edit_keeps_a_hide_made_while_the_form_was_open(member):
    photo = PhotoFactory(number=12)
    form = PhotoForm(
        QueryDict("year=1956&tags-TOTAL_FORMS=0&tags-INITIAL_FORMS=0"),
        instance=photo,
        this_year=2026,
        stored=PhotoDetails.of(photo),
    )
    hidden_at = datetime(2026, 12, 1, tzinfo=timezone.utc)
    Photo.objects.filter(pk=photo.pk).update(hidden_at=hidden_at)

    assert form.is_valid()
    PhotoDetailsSave.run(photo, form.details(), form.seen())

    photo.refresh_from_db()
    assert (photo.year, photo.hidden_at) == (1956, hidden_at)


def test_the_author_edits_their_comment_and_it_shows_edited(member_client, member):
    comment = CommentFactory(photo=PhotoFactory(number=12), author=member)

    response = member_client.post(
        reverse("photos:comment_edit", args=[comment.pk]), {"text": "Čia senelis"}
    )

    comment.refresh_from_db()
    assert response.url == reverse("photos:photo", args=[12]) + "#komentarai"
    assert comment.text == "Čia senelis"
    assert re.search(
        r"\(redaguota\).*?<p>Čia senelis</p>", page(member_client, 12), re.S
    )


def test_an_unchanged_comment_is_not_marked_edited(member_client, member):
    comment = CommentFactory(author=member, text="Čia senelis")

    member_client.post(
        reverse("photos:comment_edit", args=[comment.pk]), {"text": "Čia senelis"}
    )

    comment.refresh_from_db()
    assert comment.edited_at is None


def test_the_author_sees_edit_and_delete_on_their_comment(member_client, member):
    comment = CommentFactory(photo=PhotoFactory(number=12), author=member)

    html = page(member_client, 12)

    assert reverse("photos:comment_edit", args=[comment.pk]) in html
    assert reverse("photos:comment_delete", args=[comment.pk]) in html


def test_another_member_sees_no_edit_or_delete(member_client):
    comment = CommentFactory(photo=PhotoFactory(number=12), author__username="jonas")

    html = page(member_client, 12)

    assert reverse("photos:comment_edit", args=[comment.pk]) not in html
    assert reverse("photos:comment_delete", args=[comment.pk]) not in html


@pytest.mark.parametrize("name", ["photos:comment_edit", "photos:comment_delete"])
def test_another_member_may_not_change_a_comment(member_client, name):
    comment = CommentFactory(author__username="jonas", text="Čia senelis")

    url = reverse(name, args=[comment.pk])
    answers = (
        member_client.get(url).status_code,
        member_client.post(url, {"text": "x"}).status_code,
    )

    comment.refresh_from_db()
    assert answers == (403, 403)
    assert comment.text == "Čia senelis"


def test_the_author_deletes_their_comment(member_client, member):
    comment = CommentFactory(photo=PhotoFactory(number=12), author=member)

    response = member_client.post(reverse("photos:comment_delete", args=[comment.pk]))

    assert response.url == reverse("photos:photo", args=[12]) + "#komentarai"
    assert not Comment.objects.exists()


def test_an_administrator_deletes_any_comment(staff_client):
    comment = CommentFactory(photo=PhotoFactory(number=12), author__username="jonas")

    html = page(staff_client, 12)
    staff_client.post(reverse("photos:comment_delete", args=[comment.pk]))

    assert reverse("photos:comment_delete", args=[comment.pk]) in html
    assert reverse("photos:comment_edit", args=[comment.pk]) not in html
    assert not Comment.objects.exists()


def test_an_administrator_may_not_edit_anothers_comment(staff_client):
    comment = CommentFactory(author__username="jonas")

    response = staff_client.get(reverse("photos:comment_edit", args=[comment.pk]))

    assert response.status_code == 403


def test_a_comment_on_a_photo_out_of_sight_is_not_found(member_client, member):
    comment = CommentFactory(photo=PhotoFactory(published=False), author=member)

    response = member_client.get(reverse("photos:comment_edit", args=[comment.pk]))

    assert response.status_code == 404


def test_delete_asks_first_and_keeps_the_comment(member_client, member):
    comment = CommentFactory(author=member, text="Čia senelis")

    response = member_client.get(reverse("photos:comment_delete", args=[comment.pk]))

    assert "Čia senelis" in response.content.decode()
    assert Comment.objects.exists()


def test_a_changed_comment_returns_to_where_the_photo_was_opened(member_client, member):
    comment = CommentFactory(photo=PhotoFactory(number=12), author=member)
    url = reverse("photos:comment_edit", args=[comment.pk]) + "?next=/asmuo/3/"

    response = member_client.post(url, {"text": "Čia senelis"})

    assert response.url == "/nuotrauka/12/?next=%2Fasmuo%2F3%2F#komentarai"


def test_photo_page_queries_do_not_grow_with_tags_comments_collections(
    member_client,
):
    photo = PhotoFactory(number=12)

    def count(each: int) -> int:
        for _ in range(each):
            TagFactory(photo=photo, person__name=f"P {uuid4()}")
            CommentFactory(photo=photo, author=UserFactory(username=f"n{uuid4()}"))
            photo.collections.add(*Collection.objects.named([f"R {uuid4()}"]))
        with CaptureQueriesContext(connection) as queries:
            member_client.get(reverse("photos:photo", args=[12]))
        return len(queries)

    assert count(2) == count(4)


def test_an_empty_comment_is_refused_on_the_photo_page(member_client):
    PhotoFactory(number=12)

    response = member_client.post(reverse("photos:comment", args=[12]), {"text": ""})

    assert response.status_code == 400
    assert "photos/photo.html" in [t.name for t in response.templates]
    assert not Comment.objects.exists()


def test_a_year_after_the_one_the_form_is_given_is_refused():
    photo = PhotoFactory()
    form = PhotoForm(
        QueryDict("year=1956&tags-TOTAL_FORMS=0&tags-INITIAL_FORMS=0"),
        instance=photo,
        this_year=1955,
        stored=PhotoDetails.of(photo),
    )

    assert form.errors["year"] == ["Metai turi būti tarp 1839 ir 1955."]
