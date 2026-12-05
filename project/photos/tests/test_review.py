import io
import re
import zipfile

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse

from ..models import Photo
from ..services.archive_upload import UploadError, extract_archive
from . import archive
from .factories import BatchFactory, PhotoFactory

pytestmark = pytest.mark.django_db


def zipped(folder, prefix="OldPhotosArchive/", extra=()) -> SimpleUploadedFile:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as z:
        for path in folder.rglob("*"):
            if path.is_file():
                z.write(path, prefix + path.relative_to(folder).as_posix())
        for name, data in extra:
            z.writestr(name, data)
    return SimpleUploadedFile("archive.zip", buffer.getvalue())


@pytest.mark.parametrize("url", ["photos:review", "users:invites"])
def test_members_cannot_review(member_client, url):
    assert member_client.get(reverse(url)).status_code == 403


def test_review_lists_batches_with_unpublished_counts(staff_client):
    PhotoFactory(number=1, batch=BatchFactory(number=1))
    PhotoFactory(number=2, batch=BatchFactory(number=1), published=False)
    PhotoFactory(
        number=3, batch=BatchFactory(number=2), status=Photo.Status.BACK_MISSING
    )

    content = staff_client.get(reverse("photos:review")).content.decode()

    rows = re.findall(
        r'<tr data-batch="(\d+)">.*?class="review__total">(\d+)<.*?class="review__hidden">(\d+)<.*?class="review__problems">(\d+)<',
        content,
        re.S,
    )
    assert rows == [("2", "1", "0", "1"), ("1", "2", "1", "0")]


def test_a_zip_upload_imports_the_archive(staff_client, tmp_path):
    folder = archive.build(tmp_path / "a", [archive.row(1), archive.row(2)])

    response = staff_client.post(
        reverse("photos:review"), {"archive": zipped(folder)}, follow=True
    )

    assert list(Photo.objects.values_list("number", flat=True)) == [1, 2]
    assert "Įkelta: 2, praleista: 0, klaidų: 0" in response.content.decode()


def test_a_bad_upload_says_why(staff_client):
    upload = SimpleUploadedFile("archive.zip", b"not a zip")

    response = staff_client.post(
        reverse("photos:review"), {"archive": upload}, follow=True
    )

    assert "Tai ne zip failas" in response.content.decode()


@pytest.mark.parametrize(
    "extra, message",
    [
        ([("../evil.txt", "x")], "Netinkamas kelias zip faile: ../evil.txt"),
        ([("/abs.txt", "x")], "Netinkamas kelias zip faile: /abs.txt"),
        ([("copy/manifest.csv", "id")], "Zip faile turi būti vienas manifest.csv"),
    ],
)
def test_extract_refuses_unsafe_or_unclear_zips(tmp_path, extra, message):
    folder = archive.build(tmp_path / "a", [archive.row(1)])

    with pytest.raises(UploadError, match=re.escape(message)):
        extract_archive(zipped(folder, extra=extra), tmp_path / "out")


def test_extract_skips_the_full_scans(tmp_path):
    folder = archive.build(tmp_path / "a", [archive.row(1)])
    archive.image(folder / "raw" / "batch_0001" / "front.png")

    root = extract_archive(zipped(folder), tmp_path / "out")

    assert sorted(p.relative_to(root).as_posix() for p in root.rglob("*.*")) == [
        "manifest.csv",
        "photos/0001_back.jpg",
        "photos/0001_front.jpg",
        "raw/batch_0001/front_preview.jpg",
    ]


def test_extract_refuses_a_zip_too_big_unpacked(tmp_path, settings):
    settings.ARCHIVE_UPLOAD_MAX_BYTES = 100
    folder = archive.build(tmp_path / "a", [archive.row(1)])

    with pytest.raises(UploadError, match="Zip failas per didelis"):
        extract_archive(zipped(folder), tmp_path / "out")


def test_publishing_a_batch_shows_all_its_photos(staff_client):
    batch = BatchFactory(number=4)
    PhotoFactory(number=1, batch=batch, published=False)
    PhotoFactory(number=2, batch=batch, published=False)
    PhotoFactory(number=3, batch=BatchFactory(number=5), published=False)

    staff_client.post(reverse("photos:batch_publish", args=[4]))

    assert list(Photo.objects.values_list("number", "published")) == [
        (1, True),
        (2, True),
        (3, False),
    ]


@pytest.mark.parametrize("before, after", [(True, False), (False, True)])
def test_one_photo_can_be_shown_or_hidden(staff_client, before, after):
    photo = PhotoFactory(number=1, published=before)

    response = staff_client.post(reverse("photos:photo_toggle", args=[1]))

    photo.refresh_from_db()
    assert photo.published == after
    assert response.url == reverse("photos:batch", args=[photo.batch.number])


def test_batch_page_shows_each_photo_and_its_state(staff_client):
    batch = BatchFactory(number=4)
    PhotoFactory(number=1, batch=batch, status=Photo.Status.BACK_MISSING)
    PhotoFactory(number=2, batch=batch, published=False)

    content = staff_client.get(reverse("photos:batch", args=[4])).content.decode()

    cards = re.findall(
        r'data-photo="(\d+)" data-state="(\w+)".*?class="review-card__status">([^<]+)<',
        content,
        re.S,
    )
    assert cards == [("1", "shown", "Trūksta nugarėlės"), ("2", "hidden", "Gerai")]
