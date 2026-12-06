import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from ..models import Person, Photo, Place
from ..services.model_services import PhotoModelService
from .factories import PhotoFactory

pytestmark = pytest.mark.django_db


@pytest.fixture
def photos():
    PhotoFactory(number=1)
    PhotoFactory(number=2, published=False)
    PhotoFactory(number=3, hidden_at=timezone.now())


def numbers(photos) -> list[int]:
    return sorted(photos.values_list("number", flat=True))


def test_shown_photos_are_published_and_not_hidden(photos):
    assert numbers(Photo.objects.shown()) == [1]


def test_not_hidden_photos_include_unpublished_ones(photos):
    assert numbers(Photo.objects.not_hidden()) == [1, 2]


def test_a_photo_keeps_its_files_in_a_folder_named_by_its_number():
    assert Photo(number=7).folder == "photos/0007"


def test_one_name_gives_its_row_made_when_missing():
    place = Place.objects.one("Kaunas")

    assert (place.name, Place.objects.one("Kaunas")) == ("Kaunas", place)


def test_no_name_makes_no_place():
    with pytest.raises(ValueError, match="a name is needed"):
        Place.objects.one("")

    assert not Place.objects.exists()


def queries(action) -> int:
    with CaptureQueriesContext(connection) as done:
        action()
    return len(done)


def people(count: int, start: int = 0) -> list[str]:
    return [f"Asmuo {n}" for n in range(start, start + count)]


def test_naming_costs_the_same_for_2_names_as_for_6():
    # half of each already known, half new
    Person.objects.bulk_create(Person(name=n) for n in people(1) + people(3, 10))

    two = queries(lambda: Person.objects.named(people(2)))
    six = queries(lambda: Person.objects.named(people(6, 10)))

    assert two == six


def test_names_come_back_in_order_one_row_for_a_name_in_any_case():
    ona = Person.objects.create(name="Ona")

    rows = Person.objects.named(["Jonas", "ONA", "jonas", "Ona"])

    assert [row.name for row in rows] == ["Jonas", "Ona", "Jonas", "Ona"]
    assert rows[1] == ona and rows[0] == rows[2]
    assert Person.objects.count() == 2


def test_tagging_costs_the_same_for_2_people_as_for_6():
    photo = PhotoFactory()
    everyone = Person.objects.named(people(12))
    # each time half the people are tagged already with another note
    photo.tag(dict.fromkeys(everyone[0:1], "old") | dict.fromkeys(everyone[6:9], "old"))

    two = queries(lambda: photo.tag(dict.fromkeys(everyone[0:2], "new")))
    six = queries(lambda: photo.tag(dict.fromkeys(everyone[6:12], "new")))

    assert two == six


def test_tagging_writes_each_note_and_adds_the_new_people():
    photo = PhotoFactory()
    ona, jonas = Person.objects.named(["Ona", "Jonas"])
    photo.tag({ona: "kairėje"})

    photo.tag({ona: "dešinėje", jonas: "viduryje"})

    assert sorted(photo.tags.values_list("person__name", "position_note")) == [
        ("Jonas", "viduryje"),
        ("Ona", "dešinėje"),
    ]


def test_tiles_with_their_captions_cost_the_same_for_2_as_for_6(member):
    numbers = range(1, 7)
    for number in numbers:
        PhotoFactory(number=number, place=Place.objects.create(name=f"Vieta {number}"))
    photos = PhotoModelService(member)

    two = queries(lambda: [p.caption for p in photos.tiles(numbers[:2])])
    six = queries(lambda: [p.caption for p in photos.tiles(numbers)])

    assert two == six
