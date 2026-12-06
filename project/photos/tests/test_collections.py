import json
import re

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from ..models import Collection, Revision
from .factories import PhotoFactory
from .test_duplicates import merge
from .test_photo_page import edit, page
from .test_revisions import restore

pytestmark = pytest.mark.django_db


def edit_collections(client, number, names, **fields):
    """Post the edit form with these collection rows, the photo's current
    collections sent as the ones it opened with, as the page sends them."""
    opened = list(
        Collection.objects.filter(photos__number=number).values_list("name", flat=True)
    )
    data = {
        "collections-TOTAL_FORMS": len(names),
        "collections-INITIAL_FORMS": len(opened),
        "collections_before": opened,
    }
    for i, name in enumerate(names):
        data[f"collections-{i}-name"] = name
    return edit(client, number, **data, **fields)


def collections_of(photo) -> list[str]:
    return sorted(photo.collections.values_list("name", flat=True))


def gallery(client, query) -> list[int]:
    content = client.get(reverse("photos:gallery"), query).content.decode()
    return [
        int(n)
        for n in re.findall(r'class="tile__link" href="/nuotrauka/(\d+)/', content)
    ]


def test_a_member_adds_a_collection_and_the_photo_page_shows_it(member_client):
    photo = PhotoFactory(number=12)

    response = edit_collections(member_client, 12, ["  Klasės  draugai "])

    assert response.status_code == 302
    assert collections_of(photo) == ["Klasės draugai"]
    content = page(member_client, 12)
    assert "Rinkiniai" in content
    pk = Collection.objects.get().pk
    assert f'href="/?rinkinys={pk}">Klasės draugai</a>' in content


def test_a_photo_without_collections_shows_no_row(member_client):
    PhotoFactory(number=12)

    assert "Rinkiniai" not in page(member_client, 12)


def test_a_name_typed_in_another_case_reuses_the_collection(member_client):
    PhotoFactory(number=12)
    PhotoFactory(number=13)

    edit_collections(member_client, 12, ["Klasės draugai"])
    edit_collections(member_client, 13, ["klasės DRAUGAI", "Klasės draugai"])

    assert Collection.objects.count() == 1
    assert Collection.objects.get().photos.count() == 2


def test_an_edit_drops_a_removed_collection(member_client):
    photo = PhotoFactory(number=12)
    photo.collections.add(*Collection.objects.named(["Vasara", "Klasė"]))

    edit_collections(member_client, 12, ["Klasė", ""])

    assert collections_of(photo) == ["Klasė"]


def test_a_form_without_collection_rows_keeps_them(member_client):
    photo = PhotoFactory(number=12)
    photo.collections.add(*Collection.objects.named(["Vasara"]))

    edit(member_client, 12, description="Prie upės")

    assert collections_of(photo) == ["Vasara"]


def test_the_edit_form_shows_current_collections_and_suggests_seen_ones(
    member_client,
):
    PhotoFactory(number=12).collections.add(*Collection.objects.named(["Vasara"]))
    PhotoFactory(number=13).collections.add(*Collection.objects.named(["Klasė"]))
    PhotoFactory(number=14, published=False).collections.add(
        *Collection.objects.named(["Slapta"])
    )

    content = member_client.get(
        reverse("photos:photo_edit", args=[12])
    ).content.decode()

    assert re.search(r'name="collections-0-name"[^>]*value="Vasara"', content)
    assert '<datalist id="collections">' in content
    assert '<option value="Klasė">' in content
    assert "Slapta" not in content


def test_the_gallery_filters_by_a_collection_showing_only_visible_photos(
    member_client,
):
    klase = Collection.objects.named(["Klasė"])[0]
    PhotoFactory(number=1).collections.add(klase)
    PhotoFactory(number=2)
    PhotoFactory(number=3, published=False).collections.add(klase)
    PhotoFactory(number=4, hidden_at="2026-12-01T10:00:00Z").collections.add(klase)

    assert gallery(member_client, {"rinkinys": klase.pk}) == [1]


def test_the_gallery_offers_only_collections_on_visible_photos(member_client):
    PhotoFactory(number=1).collections.add(*Collection.objects.named(["Klasė"]))
    PhotoFactory(number=2, published=False).collections.add(
        *Collection.objects.named(["Slapta"])
    )

    content = member_client.get(reverse("photos:gallery")).content.decode()

    assert 'name="rinkinys"' in content
    assert "Visi rinkiniai" in content
    assert "Klasė" in content
    assert "Slapta" not in content


def test_a_gallery_without_collections_has_no_collection_filter(member_client):
    PhotoFactory(number=1)

    content = member_client.get(reverse("photos:gallery")).content.decode()

    assert 'name="rinkinys"' not in content


def test_a_collection_filter_costs_the_same_for_2_photos_as_for_6(member_client):
    klase = Collection.objects.named(["Klasė"])[0]

    def count(photos: int) -> int:
        for n in range(photos):
            photo = PhotoFactory(year=1950)
            photo.collections.add(klase, *Collection.objects.named([f"Kita {n}"]))
        with CaptureQueriesContext(connection) as queries:
            member_client.get(reverse("photos:gallery"), {"rinkinys": klase.pk})
        return len(queries)

    assert count(2) == count(4)


def test_search_finds_a_collection_name(member_client):
    PhotoFactory(number=1).collections.add(
        *Collection.objects.named(["Klasės draugai"])
    )
    PhotoFactory(number=2)

    assert gallery(member_client, {"paieska": "draug"}) == [1]


def test_the_viewer_follows_the_collection_filter(member_client):
    klase = Collection.objects.named(["Klasė"])[0]
    PhotoFactory(number=1).collections.add(klase)
    PhotoFactory(number=2)

    response = member_client.get(reverse("photos:viewer"), {"rinkinys": klase.pk})

    numbers = [int(p["number"]) for p in json.loads(response.content)["photos"]]
    assert numbers == [1]


def test_a_collection_change_is_a_revision_and_restore_brings_it_back(
    staff_client, staff
):
    photo = PhotoFactory(number=12)
    photo.collections.add(*Collection.objects.named(["Vasara"]))

    edit_collections(staff_client, 12, ["Klasė"])

    first = photo.revisions.get(author=None)
    assert first.snapshot["collections"] == ["Vasara"]
    assert photo.revisions.get(author=staff).snapshot["collections"] == ["Klasė"]
    history = staff_client.get(reverse("photos:history", args=[12])).content.decode()
    assert ("Vasara" in history, "Klasė" in history) == (True, True)

    restore(staff_client, first)

    assert collections_of(photo) == ["Vasara"]


def test_restoring_a_revision_from_before_collections_keeps_them(staff_client):
    photo = PhotoFactory(number=12, description="")
    photo.collections.add(*Collection.objects.named(["Vasara"]))
    old = Revision.objects.create(
        photo=photo,
        snapshot={
            "year": 1950,
            "year_precision": "exact",
            "place": "",
            "description": "",
            "tags": [],
        },
    )

    restore(staff_client, old)

    photo.refresh_from_db()
    assert photo.year == 1950
    assert collections_of(photo) == ["Vasara"]


def test_a_merge_adds_the_duplicates_collections_to_the_kept_photo(staff_client):
    kept = PhotoFactory(number=1)
    kept.collections.add(*Collection.objects.named(["Vasara"]))
    PhotoFactory(number=2).collections.add(
        *Collection.objects.named(["Klasė", "Vasara"])
    )

    merge(staff_client, 2, kept=1)

    assert collections_of(kept) == ["Klasė", "Vasara"]


def test_a_form_opened_before_another_members_save_keeps_their_collection(
    member_client,
):
    photo = PhotoFactory(number=12)
    photo.collections.add(*Collection.objects.named(["Vasara"]))
    # the form was opened showing only Vasara; meanwhile another member adds Klasė
    photo.collections.add(*Collection.objects.named(["Klasė"]))

    edit(
        member_client,
        12,
        **{
            "collections-TOTAL_FORMS": 2,
            "collections-INITIAL_FORMS": 1,
            "collections-0-name": "Vasara",
            "collections-1-name": "Ruduo",
            "collections_before": ["Vasara"],
        },
    )

    assert collections_of(photo) == ["Klasė", "Ruduo", "Vasara"]


def test_a_stale_form_removes_only_what_its_member_struck_out(member_client):
    photo = PhotoFactory(number=12)
    photo.collections.add(*Collection.objects.named(["Vasara", "Klasė"]))

    edit(
        member_client,
        12,
        **{
            "collections-TOTAL_FORMS": 1,
            "collections-INITIAL_FORMS": 1,
            "collections-0-name": "",
            "collections_before": ["Vasara"],
        },
    )

    assert collections_of(photo) == ["Klasė"]


def test_a_name_typed_in_a_stale_form_that_another_member_added_is_kept(
    member_client,
):
    photo = PhotoFactory(number=12)
    # the form was opened with no collections; meanwhile another member adds Klasė
    photo.collections.add(*Collection.objects.named(["Klasė"]))

    edit(
        member_client,
        12,
        **{
            "collections-TOTAL_FORMS": 1,
            "collections-INITIAL_FORMS": 0,
            "collections-0-name": "Klasė",
        },
    )

    assert collections_of(photo) == ["Klasė"]


def test_the_edit_form_sends_the_collections_it_opened_with(member_client):
    PhotoFactory(number=12).collections.add(*Collection.objects.named(["Vasara"]))

    content = member_client.get(
        reverse("photos:photo_edit", args=[12])
    ).content.decode()

    assert '<input type="hidden" name="collections_before" value="Vasara">' in content


def test_a_collection_name_too_long_saves_nothing(member_client):
    photo = PhotoFactory(number=12, year=1956)
    too_long = "K" * (Collection._meta.get_field("name").max_length + 1)

    response = edit_collections(member_client, 12, [too_long], year="1960")

    photo.refresh_from_db()
    assert (response.status_code, photo.year, collections_of(photo)) == (200, 1956, [])
    assert "iš nedaugiau kaip 120 ženklų" in response.content.decode()
