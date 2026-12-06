"""Several files dropped on the upload page at once, paired by their names."""

import html
import re

import pytest
from django.core.files.storage import FileSystemStorage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse

from ..models import Photo
from ..services.upload_pairing import SIDE_PATTERN, FilePairing
from .factories import PhotoFactory
from .helpers import jpeg, stored

pytestmark = pytest.mark.django_db


def drop(client, *files, **fields):
    """Post files as the drop zone does: (name, content) pairs under one field."""
    uploads = [SimpleUploadedFile(name, content) for name, content in files]
    return client.post(reverse("photos:upload"), {"files": uploads, **fields})


@pytest.mark.parametrize(
    ("front", "back"),
    [
        ("vestuves_front.jpg", "vestuves_back.jpg"),
        ("Vestuves-FRONT.JPG", "vestuves-back.jpeg"),
        ("0401_front.heic", "0401_back.HEIC"),
        ("vestuves.jpg", "vestuves_back.jpg"),
        ("vestuves front.jpg", "vestuves back.jpg"),
    ],
)
def test_a_front_and_a_back_pair_by_name(front, back):
    assert FilePairing.run([back, front]) == ([{"front": 1, "back": 0}], {})


def test_a_file_without_a_side_is_a_front_alone():
    assert FilePairing.run(["IMG_0001.jpg", "IMG_0002.HEIC"]) == (
        [{"front": 0}, {"front": 1}],
        {},
    )


def test_photos_come_in_name_order():
    pairs, errors = FilePairing.run(["b.jpg", "a_back.jpg", "c.jpg", "a_front.jpg"])

    assert pairs == [{"front": 3, "back": 1}, {"front": 0}, {"front": 2}]
    assert not errors


def test_a_back_without_its_front_is_an_error():
    pairs, errors = FilePairing.run(["a_front.jpg", "b_back.jpg"])

    assert pairs == [{"front": 0}]
    assert list(errors) == [1]


def test_two_fronts_of_one_photo_are_an_error():
    pairs, errors = FilePairing.run(["a.jpg", "A_front.jpg", "a_back.jpg"])

    assert pairs == []
    assert sorted(errors) == [0, 1, 2]


def test_a_word_inside_the_name_is_not_a_side():
    assert FilePairing.run(["backyard.jpg", "frontier.jpg"]) == (
        [{"front": 0}, {"front": 1}],
        {},
    )


def test_dropped_files_become_photos_paired_by_name(member_client):
    response = drop(
        member_client,
        ("vestuves_back.jpg", jpeg("white")),
        ("vestuves_front.jpg", jpeg("red")),
        ("kaimas.jpg", jpeg("green")),
    )

    kaimas, vestuves = Photo.objects.order_by("number")
    assert (kaimas.number, vestuves.number) == (9001, 9002)
    assert kaimas.status == Photo.Status.FRONT_ONLY
    assert vestuves.status == Photo.Status.OK
    assert stored(vestuves, "back") != stored(vestuves, "front")
    assert response.status_code == 302
    assert response["Location"] == reverse("photos:upload") + "?ikelta=9001,9002"


def test_one_dropped_photo_opens_its_description(member_client):
    response = drop(member_client, ("a_front.jpg", jpeg()), ("a_back.jpg", jpeg()))

    assert response["Location"] == reverse("photos:photo_edit", args=[9001])


def test_the_phone_mark_covers_every_dropped_photo(member_client):
    drop(member_client, ("a.jpg", jpeg()), ("b.jpg", jpeg()), phone="on")

    assert set(Photo.objects.values_list("source", flat=True)) == {Photo.Source.PHONE}


def test_a_back_without_a_front_refuses_the_whole_drop(member_client, media_root):
    response = drop(member_client, ("a.jpg", jpeg()), ("b_back.jpg", jpeg()))

    assert response.status_code == 200
    assert not Photo.objects.exists()
    assert "b_back.jpg" in response.content.decode()
    assert "Nėra šios nugarėlės priekio" in response.content.decode()


def test_a_bad_file_is_named_and_nothing_is_saved(member_client, media_root):
    response = drop(member_client, ("a.jpg", jpeg()), ("laiskas.pdf", b"%PDF-1.4"))

    assert not Photo.objects.exists()
    text = response.content.decode()
    assert "laiskas.pdf: Tai ne nuotraukos failas." in text


def test_too_many_files_at_once_are_refused(member_client, settings):
    settings.UPLOAD_MAX_FILES = 3
    files = [(f"{n}.jpg", b"x") for n in range(4)]

    response = drop(member_client, *files)

    assert response.status_code == 200
    assert not Photo.objects.exists()
    assert "Vienu kartu daugiausia 3 failų" in response.content.decode()


def test_nothing_chosen_asks_for_a_photo(member_client):
    response = member_client.post(reverse("photos:upload"), {})

    assert "Pasirinkite bent vieną nuotrauką." in response.content.decode()


def test_a_back_chosen_alone_asks_for_its_front(member_client):
    back = SimpleUploadedFile("back.jpg", jpeg())
    response = member_client.post(reverse("photos:upload"), {"back": back})

    assert not Photo.objects.exists()
    assert "Pasirinkite ir priekį." in response.content.decode()


def test_the_two_separate_fields_still_work_without_scripts(member_client):
    front = SimpleUploadedFile("IMG_1.jpg", jpeg("red"))
    back = SimpleUploadedFile("IMG_2.jpg", jpeg("white"))
    member_client.post(reverse("photos:upload"), {"front": front, "back": back})

    assert Photo.objects.get().status == Photo.Status.OK


def uploaded(response) -> list[int]:
    """The photos the upload page lists to describe next, by their edit links."""
    links = r'class="uploaded__item" href="/nuotrauka/(\d+)/keisti/"'
    return [int(n) for n in re.findall(links, response.content.decode())]


def test_the_page_lists_the_photos_just_uploaded(member_client):
    PhotoFactory(number=9001, published=True)
    PhotoFactory(number=9002, published=False)

    response = member_client.get(reverse("photos:upload") + "?ikelta=9001,9002,x")

    assert uploaded(response) == [9001]


def test_the_page_explains_how_to_name_a_back(member_client):
    text = member_client.get(reverse("photos:upload")).content.decode()

    assert ("vardas_front.jpg" in text, "vardas_back.jpg" in text) == (True, True)
    assert "Pasirinkti failus" in text


@pytest.mark.parametrize("value", ["%C2%B2", "9" * 5000, "99999999999999999999", ""])
def test_a_made_up_uploaded_list_shows_nothing(member_client, value):
    response = member_client.get(reverse("photos:upload") + f"?ikelta={value}")

    assert (response.status_code, uploaded(response)) == (200, [])


def test_dots_separate_the_side_too():
    assert FilePairing.run(["a.front.jpg", "a.back.jpg"]) == (
        [{"front": 0, "back": 1}],
        {},
    )


def test_the_same_name_twice_is_an_error():
    assert sorted(FilePairing.run(["a.jpg", "a.heic"])[1]) == [0, 1]


def test_every_bad_file_is_named_even_an_empty_one(member_client):
    response = drop(
        member_client,
        ("tuscias.jpg", b""),
        ("laiskas.pdf", b"%PDF"),
        ("geras.jpg", jpeg()),
    )

    text = response.content.decode()
    assert ("tuscias.jpg" in text, "laiskas.pdf" in text) == (True, True)
    assert not Photo.objects.exists()


def test_dropped_files_and_the_separate_fields_go_up_together(member_client):
    files = [SimpleUploadedFile("a.jpg", jpeg("red"))]
    front = SimpleUploadedFile("IMG_1.jpg", jpeg("green"))
    response = member_client.post(
        reverse("photos:upload"), {"files": files, "front": front}
    )

    assert Photo.objects.count() == 2
    assert response["Location"].endswith("?ikelta=9001,9002")


def test_a_failure_midway_saves_none_of_the_drop(member_client, monkeypatch):
    # each photo writes its original, web copy and thumb: the disk fills on the
    # third photo's first file
    real = FileSystemStorage._save
    names = []

    def disk_fills(storage, name, content):
        names.append(name)
        if len(names) == 7:
            raise OSError("disk full")
        return real(storage, name, content)

    monkeypatch.setattr(FileSystemStorage, "_save", disk_fills)

    with pytest.raises(OSError, match="disk full"):
        drop(member_client, ("a.jpg", jpeg()), ("b.jpg", jpeg()), ("c.jpg", jpeg()))

    assert names[-1].startswith("photos/9003/")
    assert not Photo.objects.exists()


def test_a_lookalike_in_a_drop_names_both_photos(member_client):
    response = drop(member_client, ("a.jpg", jpeg("red")), ("b.jpg", jpeg("red")))

    messages = [str(m) for m in response.wsgi_request._messages]
    assert "9002 panaši į 9001" in messages


def test_files_too_large_together_are_refused(member_client, settings):
    settings.UPLOAD_MAX_TOTAL_MB = settings.UPLOAD_MAX_TOTAL_BYTES = 0

    response = drop(member_client, ("a.jpg", jpeg()))

    assert not Photo.objects.exists()
    assert "Visi failai kartu didesni nei 0 MB" in response.content.decode()


def test_the_upload_page_names_the_limits_the_settings_give(member_client, settings):
    settings.PHOTO_MAX_MB, settings.PHOTO_MAX_BYTES = 12, 12_000_000
    settings.UPLOAD_MAX_TOTAL_MB, settings.UPLOAD_MAX_TOTAL_BYTES = 30, 30_000_000
    settings.UPLOAD_MAX_FILES = 5

    text = member_client.get(reverse("photos:upload")).content.decode()

    assert re.search(
        r'class="panel__lead">JPEG arba telefono HEIC nuotrauka, iki 12 MB', text
    )
    assert 'data-text-too-big="Failas didesnis nei 12 MB."' in text
    assert 'data-max-bytes="12000000"' in text
    assert 'data-max-total="30000000"' in text
    assert 'data-max-files="5"' in text


def test_a_big_file_is_refused_with_the_size_the_settings_give(member_client, settings):
    settings.PHOTO_MAX_MB = settings.PHOTO_MAX_BYTES = 0

    response = drop(member_client, ("didele.jpg", jpeg()))

    assert "didele.jpg: Failas didesnis nei 0 MB." in response.content.decode()
    assert not Photo.objects.exists()


def test_the_drop_zone_pairs_by_the_pattern_the_server_pairs_by(member_client):
    text = member_client.get(reverse("photos:upload")).content.decode()

    assert f'data-side-pattern="{html.escape(SIDE_PATTERN)}"' in text
