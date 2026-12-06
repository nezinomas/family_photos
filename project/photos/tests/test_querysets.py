import pytest
from django.utils import timezone

from ..models import Photo, Place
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


def test_no_name_gives_no_place():
    assert Place.objects.one("") is None
