from pathlib import Path

import pytest
from django.core.management import call_command
from PIL import Image

from ..models import Batch, Photo
from ..services.archive_import import ArchiveError, ArchiveImport, parse_year
from . import archive
from .factories import PhotoFactory

pytestmark = pytest.mark.django_db


def test_a_batch_imports_its_photos_unpublished(tmp_path):
    root = archive.build(tmp_path / "a", [archive.row(1), archive.row(2)])

    report = ArchiveImport.run(root)

    batch = Batch.objects.get()
    assert report.created == [1, 2]
    assert (batch.number, batch.with_backs) == (1, True)
    assert batch.front_preview.name == "batches/0001/front_preview.jpg"
    assert list(Photo.objects.values_list("number", "published")) == [
        (1, False),
        (2, False),
    ]


def test_a_photo_keeps_its_original_and_gets_smaller_copies(tmp_path, media_root):
    root = archive.build(tmp_path / "a", [archive.row(7)])

    ArchiveImport.run(root)

    photo = Photo.objects.get()
    sizes = {
        name: Image.open(media_root / getattr(photo, name).name).size
        for name in ("front", "front_web", "front_thumb", "back_web")
    }
    assert sizes == {
        "front": (2400, 1600),
        "front_web": (1600, 1067),
        "front_thumb": (480, 320),
        "back_web": (1600, 1067),
    }
    assert (photo.web_width, photo.web_height) == (1600, 1067)
    assert photo.front.name == "photos/0007/front.jpg"


def test_fronts_only_batch_has_no_backs(tmp_path):
    rows = [archive.row(3, batch_type="fronts only", back="", status="front only")]
    root = archive.build(tmp_path / "a", rows)

    ArchiveImport.run(root)

    photo = Photo.objects.get()
    assert (photo.batch.with_backs, photo.back.name, photo.status) == (
        False,
        "",
        "front only",
    )


def test_a_back_without_front_is_kept(tmp_path):
    rows = [archive.row(4, front="", status="back without front")]
    root = archive.build(tmp_path / "a", rows)

    ArchiveImport.run(root)

    photo = Photo.objects.get()
    assert (photo.front.name, photo.back.name) == ("", "photos/0004/back.jpg")


def test_photos_already_imported_are_skipped(tmp_path):
    PhotoFactory(number=1)
    root = archive.build(tmp_path / "a", [archive.row(1), archive.row(2)])

    report = ArchiveImport.run(root)

    assert (report.created, report.skipped) == ([2], [1])


def test_a_second_run_imports_only_new_rows(tmp_path):
    root = archive.build(tmp_path / "a", [archive.row(1)])
    ArchiveImport.run(root)
    archive.build(root, [archive.row(1), archive.row(2, batch=2)])

    report = ArchiveImport.run(root)

    assert (report.created, report.skipped) == ([2], [1])
    assert list(Batch.objects.order_by("number").values_list("number")) == [
        (1,),
        (2,),
    ]


@pytest.mark.parametrize(
    "overrides, error",
    [
        ({"front": "../secret.jpg"}, "0005: failas už archyvo ribų: ../secret.jpg"),
        ({"front": "photos/missing.jpg"}, "0005: nėra failo photos/missing.jpg"),
        ({"status": "lost"}, "0005: nežinoma būsena lost"),
        ({"id": "abc"}, "abc: netinkamas numeris"),
        ({"front": "", "back": ""}, "0005: nėra nei priekio, nei nugarėlės"),
    ],
)
def test_a_bad_row_is_reported_and_left_out(tmp_path, overrides, error):
    root = archive.build(tmp_path / "a", [archive.row(1)])
    archive.build(root, [archive.row(1), archive.row(5, **overrides)], images=False)

    report = ArchiveImport.run(root)

    assert (report.created, report.errors) == ([1], [error])


def test_a_file_that_is_not_an_image_is_reported(tmp_path):
    root = archive.build(tmp_path / "a", [archive.row(1)])
    (root / "photos" / "0001_back.jpg").write_bytes(b"not a picture")

    report = ArchiveImport.run(root)

    assert (report.created, report.errors) == (
        [],
        ["0001: ne paveikslėlis: photos/0001_back.jpg"],
    )


@pytest.mark.parametrize(
    "content, message",
    [
        (None, "Nerastas manifest.csv"),
        ("id;batch\n1;1\n", "manifest.csv trūksta stulpelių: back, batch, batch_type"),
    ],
)
def test_a_folder_without_a_good_manifest_is_refused(tmp_path, content, message):
    if content is not None:
        (tmp_path / "manifest.csv").write_text(content, encoding="utf-8")

    with pytest.raises(ArchiveError, match=message):
        ArchiveImport.run(tmp_path)


def test_the_manifest_year_and_notes_come_in(tmp_path):
    rows = [archive.row(1, year="apie 1955", notes="Vestuvės Kaune")]
    root = archive.build(tmp_path / "a", rows)

    ArchiveImport.run(root)

    photo = Photo.objects.get()
    assert (photo.year, photo.year_approximate, photo.notes) == (
        1955,
        True,
        "Vestuvės Kaune",
    )


@pytest.mark.parametrize(
    "text, expected",
    [
        ("", (None, False, "")),
        ("1955", (1955, False, "")),
        (" 1955 ", (1955, False, "")),
        ("apie 1955", (1955, True, "")),
        ("~1955", (1955, True, "")),
        ("c. 1955", (1955, True, "")),
        ("1950-1955", (1950, True, "")),
        ("1950–1955", (1950, True, "")),
        ("1950-ieji", (1950, True, "")),
        ("1830", (None, False, "Metai iš skenavimo: 1830")),
        ("prieš karą", (None, False, "Metai iš skenavimo: prieš karą")),
    ],
)
def test_parse_year(text, expected):
    assert parse_year(text) == expected


def test_the_command_prints_what_it_did(tmp_path, capsys):
    root = archive.build(tmp_path / "a", [archive.row(1)])

    call_command("import_archive", str(root))

    assert "Įkelta: 1, praleista: 0, klaidų: 0" in capsys.readouterr().out


def test_paths_are_relative_to_the_archive(tmp_path, monkeypatch):
    archive.build(tmp_path / "a", [archive.row(1)])
    monkeypatch.chdir(Path(tmp_path))

    report = ArchiveImport.run(Path("a"))

    assert report.created == [1]
