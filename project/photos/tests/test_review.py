import importlib
import io
import re
import zipfile
from datetime import datetime, timezone

import pytest
from django.apps import apps as django_apps
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from ..models import Photo
from ..services.archive_unpack import ArchiveUnpack, UploadError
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


def test_a_zip_upload_reports_what_it_skipped(staff_client, tmp_path):
    folder = archive.build(tmp_path / "a", [archive.row(1), archive.row(3)])
    (folder / "enhanced" / "0003_front.jpg").unlink()

    response = staff_client.post(
        reverse("photos:review"), {"archive": zipped(folder)}, follow=True
    )

    assert "Praleista, nėra patobulintos kopijos: 0003" in response.content.decode()


def test_a_bad_upload_says_why(staff_client):
    upload = SimpleUploadedFile("archive.zip", b"not a zip")

    response = staff_client.post(
        reverse("photos:review"), {"archive": upload}, follow=True
    )

    assert "Tai ne zip failas" in response.content.decode()


@pytest.mark.parametrize(
    ("extra", "message"),
    [
        ([("../evil.txt", "x")], "Netinkamas kelias zip faile: ../evil.txt"),
        ([("/abs.txt", "x")], "Netinkamas kelias zip faile: /abs.txt"),
        ([("copy/manifest.csv", "id")], "Zip faile turi būti vienas manifest.csv"),
    ],
)
def test_extract_refuses_unsafe_or_unclear_zips(tmp_path, extra, message):
    folder = archive.build(tmp_path / "a", [archive.row(1)])

    with pytest.raises(UploadError, match=re.escape(message)):
        ArchiveUnpack.run(zipped(folder, extra=extra), tmp_path / "out")


def test_extract_keeps_enhanced_and_skips_the_untouched_and_full_scans(tmp_path):
    folder = archive.build(tmp_path / "a", [archive.row(1)])
    archive.image(folder / "raw" / "batch_0001" / "front.png")

    root = ArchiveUnpack.run(zipped(folder), tmp_path / "out")

    assert sorted(p.relative_to(root).as_posix() for p in root.rglob("*.*")) == [
        "enhanced/0001_back.jpg",
        "enhanced/0001_front.jpg",
        "manifest.csv",
        "raw/batch_0001/back_preview.jpg",
        "raw/batch_0001/front_preview.jpg",
    ]


def test_extract_refuses_a_zip_too_big_unpacked(tmp_path, settings):
    settings.ARCHIVE_UPLOAD_MAX_BYTES = 100
    folder = archive.build(tmp_path / "a", [archive.row(1)])

    with pytest.raises(UploadError, match="Zip failas per didelis"):
        ArchiveUnpack.run(zipped(folder), tmp_path / "out")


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


SHOWN_AT = datetime(2026, 12, 1, tzinfo=timezone.utc)


@pytest.mark.parametrize(("hidden_at", "hidden"), [(None, True), (SHOWN_AT, False)])
def test_one_photo_can_be_hidden_or_shown_again(staff_client, hidden_at, hidden):
    photo = PhotoFactory(number=1, hidden_at=hidden_at)

    response = staff_client.post(reverse("photos:photo_toggle", args=[1]))

    photo.refresh_from_db()
    assert (photo.hidden_at is not None, photo.published) == (hidden, True)
    assert response.url == reverse("photos:batch", args=[photo.batch.number])


@pytest.mark.parametrize(
    ("with_backs", "lead"),
    [
        (True, "Skenuota 2026-12-01 20:30, su nugarėlėmis."),
        (False, "Skenuota 2026-12-01 20:30, tik priekiai."),
    ],
)
def test_batch_page_says_when_and_how_it_was_scanned(staff_client, with_backs, lead):
    BatchFactory(number=4, with_backs=with_backs)

    content = staff_client.get(reverse("photos:batch", args=[4])).content.decode()

    assert f'<p class="page-lead">{lead}</p>' in content


def test_batch_page_shows_each_photo_and_its_state(staff_client):
    batch = BatchFactory(number=4)
    PhotoFactory(number=1, batch=batch, status=Photo.Status.BACK_MISSING)
    PhotoFactory(number=2, batch=batch, published=False)
    PhotoFactory(number=3, batch=batch, hidden_at=SHOWN_AT)

    content = staff_client.get(reverse("photos:batch", args=[4])).content.decode()

    cards = re.findall(
        r'data-photo="(\d+)" data-state="(\w+)".*?'
        r'class="review-card__status">([^<]+)<.*?<button[^>]*>([^<]+)<',
        content,
        re.S,
    )
    assert cards == [
        ("1", "shown", "Trūksta nugarėlės", "Slėpti"),
        ("2", "waiting", "Gerai", "Slėpti"),
        ("3", "hidden", "Gerai", "Rodyti"),
    ]


def test_a_photo_hidden_before_publishing_stays_hidden(staff_client, member):
    PhotoFactory(number=1, batch=BatchFactory(number=4), published=False)
    staff_client.post(reverse("photos:photo_toggle", args=[1]))

    staff_client.post(reverse("photos:batch_publish", args=[4]))

    staff_client.force_login(member)
    assert staff_client.get(reverse("photos:photo", args=[1])).status_code == 404


def test_publishing_records_when_each_photo_is_first_shown(staff_client):
    batch = BatchFactory(number=4)
    PhotoFactory(number=1, batch=batch, published=False)
    PhotoFactory(number=2, batch=batch, shown_at=SHOWN_AT)
    PhotoFactory(number=3, batch=batch, published=False, hidden_at=SHOWN_AT)

    staff_client.post(reverse("photos:batch_publish", args=[4]))
    first = dict(Photo.objects.values_list("number", "shown_at"))
    staff_client.post(reverse("photos:batch_publish", args=[4]))

    assert dict(Photo.objects.values_list("number", "shown_at")) == first
    assert first[1] not in (None, SHOWN_AT)
    assert (first[2], first[3]) == (SHOWN_AT, None)


def test_showing_a_hidden_published_photo_records_when_first_shown(staff_client):
    photo = PhotoFactory(number=1, hidden_at=SHOWN_AT)

    staff_client.post(reverse("photos:photo_toggle", args=[1]))

    photo.refresh_from_db()
    assert photo.shown_at is not None


def test_showing_a_hidden_unpublished_photo_does_not_show_it(staff_client):
    photo = PhotoFactory(number=1, published=False, hidden_at=SHOWN_AT)

    staff_client.post(reverse("photos:photo_toggle", args=[1]))

    photo.refresh_from_db()
    assert (photo.hidden_at, photo.shown_at) == (None, None)


def test_review_counts_hidden_photos_as_not_shown(staff_client):
    PhotoFactory(number=1, batch=BatchFactory(number=1))
    PhotoFactory(number=2, batch=BatchFactory(number=1), hidden_at=SHOWN_AT)

    content = staff_client.get(reverse("photos:review")).content.decode()

    assert re.search(r'class="review__hidden">(\d+)<', content)[1] == "1"


def test_the_migration_keeps_photos_withdrawn_from_a_published_batch_hidden():
    migration = importlib.import_module(
        "project.photos.migrations.0003_hidden_at_shown_at"
    )
    shown = BatchFactory(number=1)
    PhotoFactory(number=1, batch=shown)
    PhotoFactory(number=2, batch=shown, published=False)
    PhotoFactory(number=3, batch=BatchFactory(number=2), published=False)

    migration.split_hidden_from_published(django_apps, None)

    rows = {
        number: (published, hidden_at is not None, shown_at == shown.imported_at)
        for number, published, hidden_at, shown_at in Photo.objects.values_list(
            "number", "published", "hidden_at", "shown_at"
        )
    }
    assert rows == {
        1: (True, False, True),
        2: (True, True, False),
        3: (False, False, False),
    }


def test_batch_page_queries_do_not_grow_with_photos(staff_client):
    def count(photos: int) -> int:
        for _ in range(photos):
            PhotoFactory(batch=BatchFactory(number=4), hidden_at=SHOWN_AT)
        with CaptureQueriesContext(connection) as queries:
            staff_client.get(reverse("photos:batch", args=[4]))
        return len(queries)

    assert count(2) == count(4)


def test_review_queries_do_not_grow_with_batches(staff_client):
    def count(batches: int) -> int:
        for _ in range(batches):
            PhotoFactory.create_batch(2, batch=BatchFactory())
        with CaptureQueriesContext(connection) as queries:
            staff_client.get(reverse("photos:review"))
        return len(queries)

    assert count(2) == count(4)


def test_a_review_post_without_an_archive_shows_the_form_again(staff_client):
    response = staff_client.post(reverse("photos:review"), {})

    assert response.status_code == 200
    assert response.context["form"].errors["archive"] == ["Šis laukas yra privalomas."]


def test_a_zip_upload_names_each_bad_row(staff_client, tmp_path):
    folder = archive.build(
        tmp_path / "a", [archive.row(1), archive.row(5, status="lost")]
    )

    response = staff_client.post(
        reverse("photos:review"), {"archive": zipped(folder)}, follow=True
    )

    assert "0005: nežinoma būsena lost" in response.content.decode()
