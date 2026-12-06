import re

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from ..models import Person, Revision
from ..services.person_merge import PersonMerge
from .factories import PersonFactory, PhotoFactory, PlaceFactory, TagFactory
from .test_photo_page import edit, tags_of

pytestmark = pytest.mark.django_db


def history(client, number):
    return client.get(reverse("photos:history", args=[number]))


def restore(client, revision):
    return client.post(
        reverse("photos:restore", args=[revision.photo.number, revision.pk])
    )


def a_tagged_photo(number=12):
    photo = PhotoFactory(
        number=number, year=1956, place=PlaceFactory(name="Kaunas"), description=""
    )
    TagFactory(photo=photo, person__name="Ona", position_note="kairėje")
    return photo


# recording


def test_saving_a_changed_year_records_one_revision_by_the_author(
    member_client, member
):
    photo = a_tagged_photo()

    edit(member_client, 12, year="1957", place_name="Kaunas", tags=[("Ona", "kairėje")])

    revision = photo.revisions.get(author=member)
    assert revision.snapshot["year"] == 1957
    assert revision.snapshot["tags"] == [["Ona", "kairėje"]]


def test_the_first_change_keeps_the_details_it_replaced(member_client):
    photo = a_tagged_photo()

    edit(member_client, 12, year="1957", place_name="Kaunas", tags=[("Ona", "kairėje")])

    first = photo.revisions.get(author=None)
    assert first.snapshot == {
        "year": 1956,
        "year_precision": "exact",
        "place": "Kaunas",
        "description": "",
        "tags": [["Ona", "kairėje"]],
        "collections": [],
    }


def test_saving_with_no_change_records_none(member_client):
    a_tagged_photo()

    edit(member_client, 12, year="1956", place_name="Kaunas", tags=[("Ona", "kairėje")])

    assert not Revision.objects.exists()


def test_removing_ones_own_tag_records_a_revision(member_client, member):
    photo = a_tagged_photo()
    member.person = Person.objects.get(name="Ona")
    member.save()

    member_client.post(reverse("photos:tag_remove", args=[photo.tags.get().pk]))

    assert photo.revisions.get(author=member).snapshot["tags"] == []


def test_a_person_merge_records_a_revision_on_each_photo_it_changed(
    staff_client, staff
):
    a_tagged_photo(1)
    a_tagged_photo(2)
    PhotoFactory(number=3)
    kept = PersonFactory(name="Ona Petrauskienė")

    staff_client.post(
        reverse("photos:person_merge", args=[kept.pk]),
        {"other": Person.objects.get(name="Ona").pk},
    )

    changed = Revision.objects.filter(author=staff)
    assert sorted(changed.values_list("photo__number", flat=True)) == [1, 2]
    assert changed.first().snapshot["tags"] == [["Ona Petrauskienė", "kairėje"]]


def test_a_merge_on_a_photo_never_changed_keeps_no_merged_away_name(staff_client):
    photo = a_tagged_photo()
    kept = PersonFactory(name="Ona Petrauskienė")
    staff_client.post(
        reverse("photos:person_merge", args=[kept.pk]),
        {"other": Person.objects.get(name="Ona").pk},
    )

    # the details before the merge, renamed, are the merge's own: one revision
    (revision,) = photo.revisions.all()
    assert revision.snapshot["tags"] == [["Ona Petrauskienė", "kairėje"]]


def test_an_edit_refused_by_the_form_records_nothing(member_client):
    a_tagged_photo()

    edit(member_client, 12, year="1700", tags=[("Ona", "")])

    assert not Revision.objects.exists()


# history


def test_the_history_lists_each_change_newest_first(client, member, staff):
    a_tagged_photo()
    client.force_login(member)
    edit(client, 12, year="1957", place_name="Kaunas", tags=[("Ona", "")])
    edit(client, 12, year="1958", place_name="Vilnius", tags=[])
    client.force_login(staff)

    content = history(client, 12).content.decode()

    assert "Keitimų istorija" in content
    assert re.findall(r"\b(195[678])\b", content) == ["1958", "1957", "1956"]
    assert content.count(member.display_name()) == 2
    assert "Vilnius" in content


def test_only_staff_see_the_link_to_the_history(member_client, client, staff):
    PhotoFactory(number=12)
    link = f'href="{reverse("photos:history", args=[12])}"'

    assert (
        link
        not in member_client.get(reverse("photos:photo", args=[12])).content.decode()
    )
    client.force_login(staff)
    assert link in client.get(reverse("photos:photo", args=[12])).content.decode()


def test_a_member_gets_403_on_the_history(member_client):
    PhotoFactory(number=12)

    assert history(member_client, 12).status_code == 403


def test_the_history_costs_the_same_queries_for_2_revisions_as_for_6(
    staff_client,
):
    def queries(number, changes):
        PhotoFactory(number=number)
        for year in range(1950, 1950 + changes):
            edit(staff_client, number, year=str(year))
        with CaptureQueriesContext(connection) as context:
            history(staff_client, number)
        return len(context)

    assert queries(1, 2) == queries(2, 6)


# restore


def test_restore_brings_back_year_place_and_tags_and_records_a_revision(
    staff_client, staff
):
    photo = a_tagged_photo()
    edit(staff_client, 12, year="1970", place_name="Vilnius", tags=[("Jonas", "")])
    first = photo.revisions.get(author=None)

    response = restore(staff_client, first)

    photo.refresh_from_db()
    assert response.url == reverse("photos:photo", args=[12])
    assert (photo.year, photo.place.name) == (1956, "Kaunas")
    assert tags_of(photo) == [("Ona", "kairėje")]
    assert photo.revisions.latest("pk").author == staff


def test_restore_after_a_person_was_merged_away_tags_the_kept_person(
    staff_client, staff
):
    photo = a_tagged_photo()
    edit(staff_client, 12, year="1956", place_name="Kaunas", tags=[])
    first = photo.revisions.get(author=None)
    kept = PersonFactory(name="Ona Petrauskienė")
    PersonMerge.run(kept, Person.objects.get(name="Ona"), staff)

    restore(staff_client, first)

    assert tags_of(photo) == [("Ona Petrauskienė", "kairėje")]
    assert not Person.objects.filter(name="Ona").exists()


def test_a_member_gets_403_on_restore(member_client):
    photo = a_tagged_photo()
    edit(member_client, 12, year="1970", place_name="Kaunas", tags=[])

    response = restore(member_client, photo.revisions.get(author=None))

    photo.refresh_from_db()
    assert response.status_code == 403
    assert photo.year == 1970


def test_staff_see_a_restore_button_on_each_earlier_revision(staff_client):
    a_tagged_photo()
    edit(staff_client, 12, year="1970", place_name="Kaunas", tags=[])
    edit(staff_client, 12, year="1971", place_name="Kaunas", tags=[])

    content = history(staff_client, 12).content.decode()

    assert content.count("Atkurti") == 2


def test_a_revision_of_another_photo_is_not_restored(staff_client):
    photo = a_tagged_photo()
    edit(staff_client, 12, year="1970", place_name="Kaunas", tags=[])
    PhotoFactory(number=13)
    first = photo.revisions.get(author=None)

    response = staff_client.post(reverse("photos:restore", args=[13, first.pk]))

    assert response.status_code == 404


def test_a_merge_keeps_the_kept_persons_note_in_old_revisions(member_client, member):
    photo = PhotoFactory(number=12)
    TagFactory(photo=photo, person__name="Ona", position_note="dešinėje")
    TagFactory(photo=photo, person__name="Onutė", position_note="kairėje")
    edit(member_client, 12, tags=[])

    PersonMerge.run(
        Person.objects.get(name="Ona"), Person.objects.get(name="Onutė"), member
    )

    first = photo.revisions.get(author=None)
    assert first.snapshot["tags"] == [["Ona", "dešinėje"]]
