from datetime import UTC, datetime
from pathlib import Path

import pytest
from django.core.files.storage import FileSystemStorage
from django.core.management import call_command
from django.db import connection
from django.test.utils import CaptureQueriesContext
from hypothesis import example, given
from hypothesis import strategies as st
from PIL import Image

from ..models import FIRST_PHOTO_YEAR, Batch, Comment, Photo, year_label
from ..services.archive_import import ArchiveImport
from ..services.manifest import ArchiveError, parse_year
from . import archive
from .factories import CommentFactory, PersonFactory, PhotoFactory

pytestmark = pytest.mark.django_db

THIS_YEAR = 2026


def disk_full_once(monkeypatch, folder: str) -> None:
    """The disk is full for the first file written under this folder."""
    real = FileSystemStorage._save
    failed = []

    def save(storage, name, content):
        if name.startswith(folder) and not failed:
            failed.append(name)
            raise OSError("disk full")
        return real(storage, name, content)

    monkeypatch.setattr(FileSystemStorage, "_save", save)


def test_a_batch_imports_its_photos_unpublished(tmp_path):
    root = archive.build(tmp_path / "a", [archive.row(1), archive.row(2)])

    report = ArchiveImport.run(root, archive.NOW)

    batch = Batch.objects.get()
    assert report.created == [1, 2]
    assert (batch.number, batch.with_backs) == (1, True)
    assert (batch.front_preview.name, batch.back_preview.name) == (
        "batches/0001/front_preview.jpg",
        "batches/0001/back_preview.jpg",
    )
    assert list(Photo.objects.values_list("number", "published")) == [
        (1, False),
        (2, False),
    ]


def test_a_photo_keeps_its_original_and_gets_copies_the_settings_size(
    tmp_path, media_root, settings
):
    settings.WEB_SIZE, settings.THUMB_SIZE = 300, 90
    root = archive.build(tmp_path / "a", [archive.row(7)])

    ArchiveImport.run(root, archive.NOW)

    photo = Photo.objects.get()
    sizes = {
        name: Image.open(media_root / getattr(photo, name).name).size
        for name in ("front", "front_web", "front_thumb", "back_web")
    }
    assert sizes == {
        "front": (600, 400),
        "front_web": (300, 200),
        "front_thumb": (90, 60),
        "back_web": (300, 200),
    }
    assert (photo.web_width, photo.web_height) == (300, 200)
    assert photo.front.name == "photos/0007/front.jpg"


def test_fronts_only_batch_has_no_backs(tmp_path):
    rows = [archive.row(3, batch_type="fronts only", back="", status="front only")]
    root = archive.build(tmp_path / "a", rows)

    ArchiveImport.run(root, archive.NOW)

    photo = Photo.objects.get()
    assert (photo.batch.with_backs, photo.back.name, photo.status) == (
        False,
        "",
        "front only",
    )


def test_a_back_without_front_is_kept(tmp_path):
    rows = [archive.row(4, front="", status="back without front")]
    root = archive.build(tmp_path / "a", rows)

    ArchiveImport.run(root, archive.NOW)

    photo = Photo.objects.get()
    assert (photo.front.name, photo.back.name) == ("", "photos/0004/back.jpg")


def test_a_photo_whose_stored_file_is_missing_gets_the_enhanced_copy(
    tmp_path, media_root
):
    PhotoFactory(number=1)
    root = archive.build(tmp_path / "a", [archive.row(1), archive.row(2)])

    report = ArchiveImport.run(root, archive.NOW)

    assert (report.created, report.updated) == ([2], [1])
    assert (media_root / "photos" / "0001" / "front.jpg").is_file()


def test_a_second_run_imports_only_new_rows(tmp_path):
    root = archive.build(tmp_path / "a", [archive.row(1)])
    ArchiveImport.run(root, archive.NOW)
    archive.build(root, [archive.row(1), archive.row(2, batch=2)])

    report = ArchiveImport.run(root, archive.NOW)

    assert (report.created, report.skipped) == ([2], [1])
    assert list(Batch.objects.order_by("number").values_list("number")) == [
        (1,),
        (2,),
    ]


@pytest.mark.parametrize(
    ("overrides", "error"),
    [
        ({"status": "lost"}, "0005: nežinoma būsena lost"),
        ({"id": "abc"}, "abc: netinkamas numeris"),
        ({"id": "²"}, "²: netinkamas numeris"),
        ({"id": "٠٠٠٥"}, "٠٠٠٥: netinkamas numeris"),
        ({"front": "", "back": ""}, "0005: nėra nei priekio, nei nugarėlės"),
        ({"batch": "x"}, "0005: netinkamas partijos numeris"),
    ],
)
def test_a_bad_row_is_reported_and_left_out(tmp_path, overrides, error):
    root = archive.build(tmp_path / "a", [archive.row(1)])
    archive.build(root, [archive.row(1), archive.row(5, **overrides)], images=False)
    archive.enhanced(root, "photos/0005_front.jpg")

    report = ArchiveImport.run(root, archive.NOW)

    assert (report.created, report.errors) == ([1], [error])


def test_a_file_that_is_not_an_image_is_reported(tmp_path):
    root = archive.build(tmp_path / "a", [archive.row(1)])
    (root / "enhanced" / "0001_back.jpg").write_bytes(b"not a picture")

    report = ArchiveImport.run(root, archive.NOW)

    assert (report.created, report.errors) == (
        [],
        ["0001: ne paveikslėlis: enhanced/0001_back.jpg"],
    )


@pytest.mark.parametrize(
    ("content", "message"),
    [
        (None, "Nerastas manifest.csv"),
        ("id;batch\n1;1\n", "manifest.csv trūksta stulpelių: back, batch, batch_type"),
    ],
)
def test_a_folder_without_a_good_manifest_is_refused(tmp_path, content, message):
    if content is not None:
        (tmp_path / "manifest.csv").write_text(content, encoding="utf-8")

    with pytest.raises(ArchiveError, match=message):
        ArchiveImport.run(tmp_path, archive.NOW)


def test_the_manifest_year_and_notes_come_in(tmp_path):
    rows = [archive.row(1, year="apie 1955", notes="Vestuvės Kaune")]
    root = archive.build(tmp_path / "a", rows)

    ArchiveImport.run(root, archive.NOW)

    photo = Photo.objects.get()
    assert (photo.year, photo.year_precision, photo.notes) == (
        1955,
        "about",
        "Vestuvės Kaune",
    )


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("", (None, "exact", "")),
        ("1955", (1955, "exact", "")),
        (" 1955 ", (1955, "exact", "")),
        ("apie 1955", (1955, "about", "")),
        ("~1955", (1955, "about", "")),
        ("c. 1955", (1955, "about", "")),
        ("1950-1955", (1950, "about", "")),
        ("1950–1955", (1950, "about", "")),
        ("1950-ieji", (1950, "decade", "")),
        ("1830", (None, "exact", "Metai iš skenavimo: 1830")),
        # a year after this one
        (str(THIS_YEAR + 1), (None, "exact", f"Metai iš skenavimo: {THIS_YEAR + 1}")),
        ("prieš karą", (None, "exact", "Metai iš skenavimo: prieš karą")),
    ],
)
def test_parse_year(text, expected):
    assert parse_year(text, THIS_YEAR) == expected


@st.composite
def dated(draw) -> tuple[int, str]:
    precision = draw(st.sampled_from(Photo.YearPrecision.values))
    year = draw(st.integers(FIRST_PHOTO_YEAR, THIS_YEAR))
    if precision == Photo.YearPrecision.DECADE:
        year = max(year // 10 * 10, 1840)
    return year, precision


@given(dated())
@example((FIRST_PHOTO_YEAR, "about"))
@example((1840, "decade"))
def test_every_year_reads_back_from_its_label(year_and_precision):
    year, precision = year_and_precision

    assert parse_year(year_label(year, precision), THIS_YEAR) == (year, precision, "")


@given(dated().map(lambda dated: year_label(*dated)))
@example("1955")
@example(" 1955 ")
@example("apie 1955")
@example("~1955")
@example("c. 1955")
@example("1950-1955")
@example("1950–1955")
@example("1950-ieji")
def test_a_year_as_typed_reads_the_same_from_its_label(text):
    year, precision, _ = parse_year(text, THIS_YEAR)

    assert parse_year(year_label(year, precision), THIS_YEAR) == (year, precision, "")


def test_a_year_in_the_notes_is_not_the_photos_year(tmp_path):
    rows = [archive.row(1, year="", notes="Užrašas: Kaunas, 1955 m.")]
    root = archive.build(tmp_path / "a", rows)

    ArchiveImport.run(root, archive.NOW)

    assert Photo.objects.get().year is None


def test_the_command_prints_what_it_did(tmp_path, capsys):
    root = archive.build(tmp_path / "a", [archive.row(1)])

    call_command("import_archive", str(root))

    assert "Įkelta: 1, praleista: 0, klaidų: 0" in capsys.readouterr().out


def test_paths_are_relative_to_the_archive(tmp_path, monkeypatch):
    archive.build(tmp_path / "a", [archive.row(1)])
    monkeypatch.chdir(Path(tmp_path))

    report = ArchiveImport.run(Path("a"), archive.NOW)

    assert report.created == [1]


def stored(media_root, name: str) -> bytes:
    return (media_root / name).read_bytes()


def test_a_front_is_the_enhanced_copy(tmp_path, media_root):
    root = archive.build(tmp_path / "a", [archive.row(1)])

    ArchiveImport.run(root, archive.NOW)

    photo = Photo.objects.get()
    assert (
        stored(media_root, photo.front.name)
        == (root / "enhanced" / "0001_front.jpg").read_bytes()
    )
    assert (
        stored(media_root, photo.back.name)
        == (root / "enhanced" / "0001_back.jpg").read_bytes()
    )


def test_a_row_without_an_enhanced_front_is_skipped_and_named(tmp_path, capsys):
    root = archive.build(tmp_path / "a", [archive.row(1), archive.row(2)])
    (root / "enhanced" / "0002_front.jpg").unlink()

    call_command("import_archive", str(root))

    assert list(Photo.objects.values_list("number", flat=True)) == [1]
    assert "Praleista, nėra patobulintos kopijos: 0002" in capsys.readouterr().out


def reimport_changed(root, sides=("front",)):
    for side in sides:
        archive.enhanced(root, f"photos/0001_{side}.jpg", colour="black")
    return ArchiveImport.run(root, archive.NOW)


def test_a_changed_enhanced_file_replaces_the_image_and_keeps_details(
    tmp_path, media_root, capsys
):
    root = archive.build(tmp_path / "a", [archive.row(1)])
    ArchiveImport.run(root, archive.NOW)
    photo = Photo.objects.get()
    Photo.objects.filter(pk=photo.pk).update(year=1960, published=True)
    photo.people.add(PersonFactory())
    CommentFactory(photo=photo)

    archive.enhanced(root, "photos/0001_front.jpg", colour="black")
    call_command("import_archive", str(root))

    photo.refresh_from_db()
    assert (
        stored(media_root, photo.front.name)
        == (root / "enhanced" / "0001_front.jpg").read_bytes()
    )
    assert Image.open(media_root / photo.front_thumb.name).getpixel((0, 0)) == (
        0,
        0,
        0,
    )
    assert (photo.year, photo.published, photo.people.count()) == (1960, True, 1)
    assert Comment.objects.filter(photo=photo).count() == 1
    assert "Atnaujinta: 0001" in capsys.readouterr().out


def test_replaced_files_go_to_previous_and_keep_their_names(tmp_path, media_root):
    root = archive.build(tmp_path / "a", [archive.row(1)])
    ArchiveImport.run(root, archive.NOW)
    old_back = stored(media_root, "photos/0001/back.jpg")

    report = reimport_changed(root, sides=("front", "back"))

    photo = Photo.objects.get()
    previous = sorted((media_root / "photos" / "0001" / "previous").iterdir())
    assert report.updated == [1]
    assert [p.name.split("-", 1)[1] for p in previous] == ["back.jpg", "front.jpg"]
    assert previous[0].read_bytes() == old_back
    assert [photo.front.name, photo.back.name, photo.front_web.name] == [
        "photos/0001/front.jpg",
        "photos/0001/back.jpg",
        "photos/0001/front_web.jpg",
    ]
    assert sorted(p.name for p in (media_root / "photos" / "0001").glob("*.jpg")) == [
        "back.jpg",
        "back_thumb.jpg",
        "back_web.jpg",
        "front.jpg",
        "front_thumb.jpg",
        "front_web.jpg",
    ]


def test_an_unchanged_reimport_changes_nothing(tmp_path, media_root):
    root = archive.build(tmp_path / "a", [archive.row(1)])
    ArchiveImport.run(root, archive.NOW)
    before = {p: p.stat().st_mtime_ns for p in media_root.rglob("*") if p.is_file()}

    report = ArchiveImport.run(root, archive.NOW)

    after = {p: p.stat().st_mtime_ns for p in media_root.rglob("*") if p.is_file()}
    assert (report.updated, report.skipped, after) == ([], [1], before)


def test_a_reimport_that_brings_the_back_takes_the_manifests_status(tmp_path):
    rows = [archive.row(5, back="", status="front only")]
    root = archive.build(tmp_path / "a", rows)
    ArchiveImport.run(root, archive.NOW)
    archive.build(root, [archive.row(5)])

    report = ArchiveImport.run(root, archive.NOW)

    photo = Photo.objects.get()
    assert (report.updated, photo.status, bool(photo.back)) == ([5], "ok", True)


def test_a_reimport_that_only_changes_the_status_takes_it(tmp_path):
    root = archive.build(tmp_path / "a", [archive.row(5, status="back missing")])
    ArchiveImport.run(root, archive.NOW)
    archive.build(root, [archive.row(5)], images=False)

    report = ArchiveImport.run(root, archive.NOW)

    assert (report.updated, Photo.objects.get().status) == ([5], "ok")


def test_a_back_only_photo_takes_a_new_status_alone(tmp_path):
    rows = [archive.row(4, front="", status="back missing")]
    root = archive.build(tmp_path / "a", rows)
    ArchiveImport.run(root, archive.NOW)
    archive.build(root, [archive.row(4, front="", status="back without front")])

    report = ArchiveImport.run(root, archive.NOW)

    assert (report.updated, Photo.objects.get().status) == ([4], "back without front")


def test_a_number_held_by_an_upload_is_not_replaced(tmp_path, capsys):
    PhotoFactory(number=9001)
    root = archive.build(tmp_path / "a", [archive.row(9001)])

    call_command("import_archive", str(root))

    assert Photo.objects.get().front.name == "photos/9001/front.jpg"
    assert (
        "Nepakeista, numeris priklauso įkeltai nuotraukai: 9001"
        in capsys.readouterr().out
    )


def test_a_row_without_an_enhanced_back_comes_in_without_it(tmp_path, capsys):
    root = archive.build(tmp_path / "a", [archive.row(1)])
    (root / "enhanced" / "0001_back.jpg").unlink()

    call_command("import_archive", str(root))

    photo = Photo.objects.get()
    assert (photo.front.name, photo.back.name) == ("photos/0001/front.jpg", "")
    assert (
        "Įkelta be nugarėlės, nėra patobulintos kopijos: 0001"
        in capsys.readouterr().out
    )


def test_the_manifest_cannot_take_an_upload_number(tmp_path):
    root = archive.build(tmp_path / "a", [archive.row(9002)])

    report = ArchiveImport.run(root, archive.NOW)

    assert (report.not_replaced, Photo.objects.exists()) == ([9002], False)


def test_the_manifest_cannot_put_a_scan_in_the_uploads_batch(tmp_path):
    root = archive.build(tmp_path / "a", [archive.row(5, batch=9000)])

    report = ArchiveImport.run(root, archive.NOW)

    assert not Photo.objects.exists()
    assert report.errors == ["0005: netinkamas partijos numeris"]


def test_a_storage_failure_is_a_row_error_and_the_import_goes_on(tmp_path, monkeypatch):
    root = archive.build(tmp_path / "a", [archive.row(1)])
    ArchiveImport.run(root, archive.NOW)
    archive.enhanced(root, "photos/0001_front.jpg", colour="black")
    archive.build(root, [archive.row(1), archive.row(2)])
    archive.enhanced(root, "photos/0001_front.jpg", colour="black")

    disk_full_once(monkeypatch, "photos/0001/previous/")
    report = ArchiveImport.run(root, archive.NOW)

    assert (report.created, report.errors) == ([2], ["0001: disk full"])
    assert Photo.objects.get(number=1).front.name == "photos/0001/front.jpg"


def test_a_reimport_costs_the_same_queries_for_more_photos(tmp_path):
    small = archive.build(tmp_path / "s", [archive.row(n) for n in (1, 2)])
    big = archive.build(tmp_path / "b", [archive.row(n) for n in range(3, 9)])
    ArchiveImport.run(small, archive.NOW)
    ArchiveImport.run(big, archive.NOW)

    with CaptureQueriesContext(connection) as two:
        ArchiveImport.run(small, archive.NOW)
    with CaptureQueriesContext(connection) as six:
        ArchiveImport.run(big, archive.NOW)

    assert len(two) == len(six)


def test_manifest_paths_written_on_windows_are_found(tmp_path):
    root = archive.build(tmp_path / "a", [archive.row(1)])
    rows = [archive.row(1, front=r"photos\0001_front.jpg", back=r"..\..\0001_back.jpg")]
    archive.build(root, rows, images=False)

    report = ArchiveImport.run(root, archive.NOW)

    assert (report.created, report.errors) == ([1], [])


def test_a_front_whose_suffix_changed_leaves_no_old_original(tmp_path, media_root):
    root = archive.build(tmp_path / "a", [archive.row(1)])
    ArchiveImport.run(root, archive.NOW)
    archive.build(root, [archive.row(1, front="photos/0001_front.png")], images=False)
    archive.image(root / "enhanced" / "0001_front.png", colour="black")

    report = ArchiveImport.run(root, archive.NOW)

    photo = Photo.objects.get()
    assert (report.updated, photo.front.name) == ([1], "photos/0001/front.png")
    assert not (media_root / "photos" / "0001" / "front.jpg").exists()


def test_a_file_of_another_kind_is_reported_as_missing(tmp_path):
    rows = [archive.row(1, front="photos/0001_front.gif", back="")]
    root = archive.build(tmp_path / "a", rows, images=False)
    archive.image(root / "enhanced" / "0001_front.gif")

    report = ArchiveImport.run(root, archive.NOW)

    assert (report.created, report.errors) == (
        [],
        ["0001: nėra failo enhanced/0001_front.gif"],
    )


def test_a_size_that_is_not_a_number_comes_in_as_0_and_is_named(tmp_path):
    root = archive.build(tmp_path / "a", [archive.row(1, width_cm="10,2")])

    report = ArchiveImport.run(root, archive.NOW)

    assert Photo.objects.get().width_cm == 0.0
    assert report.notices() == ["0001: nepavyko perskaityti width_cm: 10,2"]


def test_a_row_that_fails_names_only_its_error(tmp_path, monkeypatch):
    root = archive.build(tmp_path / "a", [archive.row(1, width_cm="10,2")])

    disk_full_once(monkeypatch, "photos/0001/")
    report = ArchiveImport.run(root, archive.NOW)

    assert (report.errors, report.notices()) == (["0001: disk full"], [])


def test_an_empty_scan_time_is_the_import_time_and_no_notice(tmp_path):
    root = archive.build(tmp_path / "a", [archive.row(1, scanned_at="")])

    report = ArchiveImport.run(root, archive.NOW)

    assert Batch.objects.get().scanned_at == archive.NOW
    assert report.notices() == []


def test_a_scan_time_with_its_offset_is_kept(tmp_path):
    rows = [archive.row(1, scanned_at="2026-12-01T18:30:00+02:00")]
    root = archive.build(tmp_path / "a", rows)

    ArchiveImport.run(root, archive.NOW)

    assert Batch.objects.get().scanned_at == datetime(2026, 12, 1, 16, 30, tzinfo=UTC)


def test_a_scan_time_that_cannot_be_read_is_the_import_time_and_is_named(tmp_path):
    root = archive.build(tmp_path / "a", [archive.row(1, scanned_at="vakar")])

    report = ArchiveImport.run(root, archive.NOW)

    assert Batch.objects.get().scanned_at == archive.NOW
    assert report.notices() == ["0001: nepavyko perskaityti scanned_at: vakar"]


def test_an_import_reads_the_batches_the_same_times_for_2_rows_as_for_6(tmp_path):
    def batch_queries(numbers) -> int:
        root = archive.build(
            tmp_path / f"r{numbers[0]}",
            [archive.row(n, batch=numbers[0]) for n in numbers],
        )
        with CaptureQueriesContext(connection) as queries:
            ArchiveImport.run(root, archive.NOW)
        return sum(
            '"photos_batch"' in q["sql"] or "`photos_batch`" in q["sql"]
            for q in queries
        )

    assert batch_queries([1, 2]) == batch_queries(list(range(3, 9)))


def test_a_lone_photo_that_fails_leaves_no_batch(tmp_path, monkeypatch):
    root = archive.build(tmp_path / "a", [archive.row(1)])

    disk_full_once(monkeypatch, "photos/0001/")
    ArchiveImport.run(root, archive.NOW)

    assert not Batch.objects.exists()


def test_a_new_batch_rolled_back_with_its_first_photo_is_made_again(
    tmp_path, monkeypatch
):
    root = archive.build(tmp_path / "a", [archive.row(1), archive.row(2)])

    disk_full_once(monkeypatch, "photos/0001/")
    report = ArchiveImport.run(root, archive.NOW)

    assert (report.created, report.errors) == ([2], ["0001: disk full"])
    assert Photo.objects.get().batch.number == 1
