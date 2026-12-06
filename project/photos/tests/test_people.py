import re
from datetime import datetime, timezone

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from ...users.models import User
from ...users.tests.factories import UserFactory
from ..models import Person, Photo, Tag
from ..services.model_services import TagModelService
from ..services.person_merge import PersonMerge
from .factories import PersonFactory, PhotoFactory, RevisionFactory, TagFactory
from .helpers import tiles

pytestmark = pytest.mark.django_db

HIDDEN_AT = datetime(2026, 12, 1, tzinfo=timezone.utc)


def person_url(person, action=""):
    return reverse(f"photos:person{action}", args=[person.pk])


def shown(response) -> list[int]:
    return tiles(response.content.decode())


# person page


def test_the_person_page_lists_only_photos_the_member_may_see(member_client):
    ona = PersonFactory(name="Ona")
    for photo in [
        PhotoFactory(number=1, year=1960),
        PhotoFactory(number=2, year=1950),
        PhotoFactory(number=3, published=False),
        PhotoFactory(number=4, hidden_at=HIDDEN_AT),
    ]:
        TagFactory(photo=photo, person=ona, position_note="kairėje")
    TagFactory(photo=PhotoFactory(number=5), person=PersonFactory(name="Jonas"))

    response = member_client.get(person_url(ona))

    assert shown(response) == [2, 1]
    assert re.search(r"<h1[^>]*>Ona</h1>", response.content.decode())


def test_staff_see_every_photo_of_a_person(staff_client):
    ona = PersonFactory(name="Ona")
    TagFactory(photo=PhotoFactory(number=1), person=ona)
    TagFactory(photo=PhotoFactory(number=3, published=False), person=ona)

    assert shown(staff_client.get(person_url(ona))) == [1, 3]


def test_a_person_seen_only_on_hidden_photos_is_not_found_by_members(member_client):
    ona = PersonFactory(name="Ona")
    TagFactory(photo=PhotoFactory(number=3, published=False), person=ona)

    assert member_client.get(person_url(ona)).status_code == 404


def test_the_person_page_costs_the_same_queries_for_2_photos_as_for_6(member_client):
    def queries(count):
        ona = PersonFactory(name=f"Ona {count}")
        for number in range(count * 100, count * 100 + count):
            TagFactory(photo=PhotoFactory(number=number), person=ona)
        with CaptureQueriesContext(connection) as context:
            member_client.get(person_url(ona))
        return len(context)

    assert queries(2) == queries(6)


def test_a_tag_on_the_photo_page_links_to_the_person_page(member_client):
    ona = PersonFactory(name="Ona")
    TagFactory(photo=PhotoFactory(number=12), person=ona)

    content = member_client.get(reverse("photos:photo", args=[12])).content.decode()

    assert f'href="{person_url(ona)}">Ona</a>' in content


# merging


def test_merging_leaves_one_person_with_every_tag_and_no_photo_twice(staff_client):
    ona = PersonFactory(name="Ona")
    onute = PersonFactory(name="Onutė")
    both, only_onute = PhotoFactory(number=1), PhotoFactory(number=2)
    TagFactory(photo=both, person=ona, position_note="")
    TagFactory(photo=both, person=onute, position_note="kairėje")
    TagFactory(photo=only_onute, person=onute, position_note="centre")
    member = UserFactory(username="onute", person=onute)

    response = staff_client.post(person_url(ona, "_merge"), {"other": onute.pk})

    member.refresh_from_db()
    assert response.url == person_url(ona)
    assert list(Person.objects.values_list("name", flat=True)) == ["Ona"]
    assert sorted(
        Tag.objects.values_list("photo__number", "person__name", "position_note")
    ) == [(1, "Ona", "kairėje"), (2, "Ona", "centre")]
    assert member.person == ona


def test_merging_keeps_the_note_already_on_the_kept_tag(staff_client):
    ona, onute = PersonFactory(name="Ona"), PersonFactory(name="Onutė")
    photo = PhotoFactory(number=1)
    TagFactory(photo=photo, person=ona, position_note="dešinėje")
    TagFactory(photo=photo, person=onute, position_note="kairėje")

    staff_client.post(person_url(ona, "_merge"), {"other": onute.pk})

    assert list(Tag.objects.values_list("position_note", flat=True)) == ["dešinėje"]


def test_a_member_cannot_merge_persons(member_client):
    ona, onute = PersonFactory(name="Ona"), PersonFactory(name="Onutė")
    TagFactory(photo=PhotoFactory(number=1), person=ona)

    response = member_client.post(person_url(ona, "_merge"), {"other": onute.pk})

    assert response.status_code == 403
    assert Person.objects.count() == 2


def test_a_person_cannot_be_merged_into_itself(staff_client):
    ona = PersonFactory(name="Ona")
    TagFactory(photo=PhotoFactory(number=1), person=ona)

    staff_client.post(person_url(ona, "_merge"), {"other": ona.pk})

    assert Person.objects.count() == 1


def test_staff_see_the_merge_form_and_members_do_not(staff_client, member):
    ona = PersonFactory(name="Ona")
    TagFactory(photo=PhotoFactory(number=1), person=ona)
    staff_page = staff_client.get(person_url(ona)).content.decode()

    staff_client.force_login(member)
    member_page = staff_client.get(person_url(ona)).content.decode()

    assert "Sujungti asmenis" in staff_page
    assert "Sujungti asmenis" not in member_page


# "This is me" and removing one's own tag


def test_a_member_says_this_is_me(member_client, member):
    ona = PersonFactory(name="Ona")
    TagFactory(photo=PhotoFactory(number=1), person=ona)

    response = member_client.post(person_url(ona, "_me"))

    member.refresh_from_db()
    assert response.url == person_url(ona)
    assert member.person == ona


def test_a_person_already_claimed_cannot_be_claimed_again(member_client, member):
    ona = PersonFactory(name="Ona")
    TagFactory(photo=PhotoFactory(number=1), person=ona)
    UserFactory(username="kita", person=ona)

    response = member_client.post(person_url(ona, "_me"))

    member.refresh_from_db()
    assert response.status_code == 403
    assert member.person is None


def test_a_member_says_this_is_not_me(member_client, member):
    ona = PersonFactory(name="Ona")
    TagFactory(photo=PhotoFactory(number=1), person=ona)
    member.person = ona
    member.save()

    member_client.post(person_url(ona, "_me"), {"undo": "1"})

    member.refresh_from_db()
    assert member.person is None


def test_a_member_removes_their_own_tag(member_client, member):
    ona = PersonFactory(name="Ona")
    tag = TagFactory(photo=PhotoFactory(number=12), person=ona)
    member.person = ona
    member.save()
    content = member_client.get(reverse("photos:photo", args=[12])).content.decode()

    response = member_client.post(reverse("photos:tag_remove", args=[tag.pk]))

    assert "Pašalinti mano žymą" in content
    assert response.url == reverse("photos:photo", args=[12])
    assert not Tag.objects.exists()


def test_another_persons_tag_answers_403(member_client, member):
    member.person = PersonFactory(name="Ona")
    member.save()
    tag = TagFactory(photo=PhotoFactory(number=12), person__name="Jonas")
    content = member_client.get(reverse("photos:photo", args=[12])).content.decode()

    response = member_client.post(reverse("photos:tag_remove", args=[tag.pk]))

    assert "Pašalinti mano žymą" not in content
    assert response.status_code == 403
    assert Tag.objects.exists()


def test_a_tag_on_a_hidden_photo_is_not_found(member_client, member):
    ona = PersonFactory(name="Ona")
    member.person = ona
    member.save()
    tag = TagFactory(photo=PhotoFactory(number=12, hidden_at=HIDDEN_AT), person=ona)

    response = member_client.post(reverse("photos:tag_remove", args=[tag.pk]))

    assert response.status_code == 404


def test_merging_two_claimed_persons_tells_staff_the_link_went(staff_client):
    ona, onute = PersonFactory(name="Ona"), PersonFactory(name="Onutė")
    TagFactory(photo=PhotoFactory(number=1), person=onute)
    first = UserFactory(username="ona", person=ona)
    second = UserFactory(username="onute", person=onute)

    response = staff_client.post(
        person_url(ona, "_merge"), {"other": onute.pk}, follow=True
    )

    first.refresh_from_db()
    second.refresh_from_db()
    assert (first.person, second.person) == (ona, None)
    assert "Onutė buvo susietas su nariu" in response.content.decode()


def test_staff_open_a_person_left_without_tags(staff_client):
    page = staff_client.get(person_url(PersonFactory(name="Ona"))).content.decode()

    assert '<h1 class="page-title">Ona</h1>' in page


def test_a_person_seen_only_on_hidden_photos_cannot_be_claimed(member_client, member):
    ona = PersonFactory(name="Ona")
    TagFactory(photo=PhotoFactory(number=3, published=False), person=ona)

    response = member_client.post(person_url(ona, "_me"))

    member.refresh_from_db()
    assert response.status_code == 404
    assert member.person is None


def test_a_member_linked_to_one_person_cannot_claim_another(member_client, member):
    ona, jonas = PersonFactory(name="Ona"), PersonFactory(name="Jonas")
    TagFactory(photo=PhotoFactory(number=1), person=jonas)
    member.person = ona
    member.save()

    response = member_client.post(person_url(jonas, "_me"))

    member.refresh_from_db()
    assert response.status_code == 403
    assert member.person == ona


def test_undo_on_a_person_one_is_not_changes_nothing(member_client, member):
    ona, jonas = PersonFactory(name="Ona"), PersonFactory(name="Jonas")
    TagFactory(photo=PhotoFactory(number=1), person=ona)
    TagFactory(photo=PhotoFactory(number=2), person=jonas)
    member.person = jonas
    member.save()

    response = member_client.post(person_url(ona, "_me"), {"undo": "1"})

    member.refresh_from_db()
    assert response.url == person_url(ona)
    assert member.person == jonas


def test_claiming_ones_own_person_again_changes_nothing(member_client, member):
    ona = PersonFactory(name="Ona")
    TagFactory(photo=PhotoFactory(number=1), person=ona)
    member.person = ona
    member.save()

    response = member_client.post(person_url(ona, "_me"))

    member.refresh_from_db()
    assert response.url == person_url(ona)
    assert member.person == ona


def test_a_person_claimed_by_another_a_moment_ago_answers_403(
    member_client, member, meanwhile
):
    ona = PersonFactory(name="Ona")
    TagFactory(photo=PhotoFactory(number=1), person=ona)
    other = UserFactory(username="kita")
    # the other member's claim lands after the check, before the save
    meanwhile(
        "UPDATE users_user SET",
        lambda: User.objects.filter(pk=other.pk).update(person=ona),
    )

    response = member_client.post(person_url(ona, "_me"))

    member.refresh_from_db()
    assert (response.status_code, member.person) == (403, None)


def test_a_revision_naming_the_merged_person_only_in_its_text_keeps_its_tags():
    kept, other = PersonFactory(name="Ona"), PersonFactory(name="Jonas")
    revision = RevisionFactory(
        photo=PhotoFactory(number=1),
        snapshot={"description": "Jonas", "tags": [["Petras", ""]]},
    )

    PersonMerge.run(kept, other, UserFactory(username="kita"))

    revision.refresh_from_db()
    assert revision.snapshot["tags"] == [["Petras", ""]]


def test_merging_costs_the_same_for_2_shared_photos_as_for_6(staff):
    def count(shared: int) -> int:
        kept = PersonFactory(name=f"Ona {shared}")
        other = PersonFactory(name=f"Onutė {shared}")
        for _ in range(shared):
            photo = PhotoFactory()
            TagFactory(photo=photo, person=kept)
            TagFactory(photo=photo, person=other, position_note="kairėje")
        with CaptureQueriesContext(connection) as queries:
            PersonMerge.run(kept, other, staff)
        return len(queries)

    assert count(2) == count(6)


def test_a_member_on_no_photo_owns_no_tag_there(member):
    member.person = PersonFactory(name="Ona")
    member.save()
    TagFactory(photo=PhotoFactory(number=12), person__name="Jonas")
    photo = Photo.objects.prefetch_related("tags").get(number=12)

    assert TagModelService(member).own_on(photo) == []
