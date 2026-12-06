import re

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from ..models import Collection
from .factories import PersonFactory, PhotoFactory

pytestmark = pytest.mark.django_db


def chips(response, group: str) -> list[tuple[str, str, str, bool]]:
    """(name, count, href, current) of each chip in a group of the browse list."""
    content = response.content.decode()
    found = re.search(
        rf'<section class="browse__group" data-group="{group}">.*?</section>',
        content,
        re.S,
    )
    if not found:
        return []
    return [
        (name.strip(), count, href.replace("&amp;", "&"), bool(current))
        for href, current, name, count in re.findall(
            r'<a class="browse__chip browse__chip--\d" href="([^"]*)"'
            r'( aria-current="true")?>'
            r'([^<]*) <span class="browse__count">(\d+)</span>',
            found.group(0),
        )
    ]


def test_the_collections_link_to_their_photos_with_counts(member_client):
    classmates = Collection.objects.create(name="Danutės klasiokai")
    summer = Collection.objects.create(name="Vasara")
    for number in (1, 2):
        PhotoFactory(number=number).collections.add(classmates)
    PhotoFactory(number=3).collections.add(summer)
    Collection.objects.create(name="Tuščias")

    response = member_client.get(reverse("photos:gallery"))

    assert chips(response, "collections") == [
        ("Danutės klasiokai", "2", f"/?rinkinys={classmates.pk}", False),
        ("Vasara", "1", f"/?rinkinys={summer.pk}", False),
    ]


def test_an_unpublished_photo_does_not_count(member_client):
    classmates = Collection.objects.create(name="Klasiokai")
    PhotoFactory(number=1, published=False).collections.add(classmates)

    response = member_client.get(reverse("photos:gallery"))

    assert chips(response, "collections") == []
    assert "browse__group" not in response.content.decode()


def test_the_chosen_chip_is_marked_and_clears_its_filter(member_client):
    classmates = Collection.objects.create(name="Klasiokai")
    PhotoFactory(number=1, year=1952).collections.add(classmates)

    response = member_client.get(
        reverse("photos:gallery"),
        {"rinkinys": classmates.pk, "decade": "1950", "page": "2", "person": ""},
    )

    assert chips(response, "collections") == [
        ("Klasiokai", "1", "/?decade=1950", True),
    ]


def test_people_count_within_the_other_filters(member_client):
    ona, jonas = PersonFactory(name="Ona"), PersonFactory(name="Jonas")
    PhotoFactory(number=1, year=1952).people.add(ona, jonas)
    PhotoFactory(number=2, year=1952).people.add(ona)
    PhotoFactory(number=3, year=1971).people.add(jonas)

    response = member_client.get(
        reverse("photos:gallery"),
        {"decade": "1950", "person": jonas.pk, "tvarka": "naujausios"},
    )

    # most photos first; each link keeps the period and the order
    assert chips(response, "people") == [
        ("Ona", "2", f"/?decade=1950&tvarka=naujausios&person={ona.pk}", False),
        ("Jonas", "1", "/?decade=1950&tvarka=naujausios", True),
    ]


def test_everyone_is_listed_by_name_after_the_most_photographed(member_client):
    people = [PersonFactory(name=f"Asmuo {letter}") for letter in "ABCDEFGHIJKLMN"]
    for number, person in enumerate(people, start=1):
        for copy in range(number):
            PhotoFactory(number=number * 100 + copy).people.add(person)

    response = member_client.get(reverse("photos:gallery"))

    assert [name for name, *_ in chips(response, "people")] == [
        "Asmuo N",
        "Asmuo M",
        "Asmuo L",
        "Asmuo K",
        "Asmuo J",
        "Asmuo I",
        "Asmuo H",
        "Asmuo G",
        "Asmuo F",
        "Asmuo E",
        "Asmuo D",
        "Asmuo C",
    ]
    everyone = chips(response, "everyone")
    assert [name for name, *_ in everyone] == [p.name for p in people]
    assert "Visi žmonės (14)" in response.content.decode()


def test_no_list_of_everyone_when_the_top_holds_them_all(member_client):
    PhotoFactory(number=1).people.add(PersonFactory(name="Ona"))

    response = member_client.get(reverse("photos:gallery"))

    assert [name for name, *_ in chips(response, "people")] == ["Ona"]
    assert chips(response, "everyone") == []


def test_the_browse_list_does_not_add_queries(member_client):
    def count():
        with CaptureQueriesContext(connection) as queries:
            member_client.get(reverse("photos:gallery"))
        return len(queries)

    PhotoFactory(number=1).people.add(PersonFactory())
    PhotoFactory(number=2).collections.add(Collection.objects.create(name="A"))
    before = count()
    for number in range(3, 9):
        photo = PhotoFactory(number=number)
        photo.people.add(PersonFactory())
        photo.collections.add(Collection.objects.create(name=f"R{number}"))

    assert count() == before


def test_a_hidden_photo_does_not_count(member_client):
    ona = PersonFactory(name="Ona")
    PhotoFactory(number=1, hidden_at=timezone.now()).people.add(ona)

    response = member_client.get(reverse("photos:gallery"))

    assert chips(response, "people") == []


def test_the_chosen_chip_stays_with_none_left_so_it_can_be_cleared(member_client):
    ona = PersonFactory(name="Ona")
    PhotoFactory(number=1, year=1952).people.add(ona)
    PhotoFactory(number=2, year=1971)

    response = member_client.get(
        reverse("photos:gallery"), {"person": ona.pk, "decade": "1970"}
    )

    assert chips(response, "people") == [("Ona", "0", "/?decade=1970", True)]


def tagged_ona(photo):
    ona = PersonFactory(name="Ona")
    photo.people.add(ona)
    return ona


def collected_ona(photo):
    ona = Collection.objects.create(name="Ona")
    photo.collections.add(ona)
    return ona


@pytest.mark.parametrize("chosen", ["²", "x", "-1", ""])
@pytest.mark.parametrize(
    ("key", "group", "on_photo"),
    [("person", "people", tagged_ona), ("rinkinys", "collections", collected_ona)],
)
def test_a_chosen_chip_that_is_no_number_chooses_none(
    member_client, key, group, on_photo, chosen
):
    item = on_photo(PhotoFactory(number=1))

    response = member_client.get(reverse("photos:gallery"), {key: chosen})

    assert chips(response, group) == [("Ona", "1", f"/?{key}={item.pk}", False)]


def test_a_phone_keeps_the_list_open_while_one_is_chosen(member_client):
    classmates = Collection.objects.create(name="Klasiokai")
    PhotoFactory(number=1).collections.add(classmates)

    closed = member_client.get(reverse("photos:gallery")).content.decode()
    chosen = member_client.get(
        reverse("photos:gallery"), {"rinkinys": classmates.pk}
    ).content.decode()

    assert '<details class="browse">' in closed
    assert '<details class="browse" open>' in chosen


def test_more_photos_set_the_name_larger(member_client):
    names = {"Vienas": 1, "Du": 2, "Penki": 5, "Dvidešimt": 20}
    number = 0
    for name, count in names.items():
        person = PersonFactory(name=name)
        for _ in range(count):
            number += 1
            PhotoFactory(number=number).people.add(person)

    content = member_client.get(reverse("photos:gallery")).content.decode()
    sizes = re.findall(
        r'class="browse__chip browse__chip--(\d)"[^>]*>([^<]*) <', content
    )

    assert {name: int(size) for size, name in sizes} == {
        "Vienas": 1,
        "Du": 2,
        "Penki": 3,
        "Dvidešimt": 4,
    }
