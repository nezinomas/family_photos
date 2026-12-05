"""Reads a scanner archive folder (manifest.csv, photos/, raw/) into Photos.

Rows whose number is already imported are skipped, so the same growing archive
can be imported again after every scanning session.
"""

import csv
import io
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.db import transaction
from django.utils import timezone
from django.utils.translation import gettext as _
from PIL import Image, ImageOps, UnidentifiedImageError

from ..models import Batch, Photo

REQUIRED_COLUMNS = {
    "id",
    "batch",
    "batch_type",
    "front",
    "back",
    "status",
    "scanned_at",
}
IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".tif", ".tiff"}
WEB_SIZE = 1600
THUMB_SIZE = 480
FIRST_PHOTO_YEAR = 1839

EXACT_YEAR = re.compile(r"^\d{4}$")
ABOUT_YEAR = re.compile(r"^(?:apie|~|c\.?|ca\.?)\s*(\d{4})$", re.IGNORECASE)
YEAR_SPAN = re.compile(r"^(\d{4})\s*[-–]\s*\d{4}$")
DECADE = re.compile(r"^(\d{3}0)\s*-?\s*(?:ieji|tieji|ais)$", re.IGNORECASE)


class ArchiveError(Exception):
    pass


class RowError(Exception):
    pass


@dataclass
class ImportReport:
    created: list[int] = field(default_factory=list)
    skipped: list[int] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    def summary(self) -> str:
        return _("Imported: %(created)s, skipped: %(skipped)s, errors: %(errors)s") % {
            "created": len(self.created),
            "skipped": len(self.skipped),
            "errors": len(self.errors),
        }


def parse_year(text: str) -> tuple[int | None, bool, str]:
    """(year, approximate, note) from the manifest's free-text year column.

    The year stays None when the text is empty or not understood; text not
    understood is kept as a note so nothing typed at the scanner is lost.
    """
    text = text.strip()
    if not text:
        return None, False, ""

    exact = EXACT_YEAR.match(text)
    approximate = ABOUT_YEAR.match(text) or YEAR_SPAN.match(text) or DECADE.match(text)
    year = int(text) if exact else int(approximate.group(1)) if approximate else 0
    if not FIRST_PHOTO_YEAR <= year <= date.today().year:
        return None, False, _("Year from scanning: %(text)s") % {"text": text}

    return year, not exact, ""


@dataclass
class Derived:
    """An image's files, read and resized before anything is saved."""

    original: bytes
    suffix: str
    web: bytes
    thumb: bytes
    web_size: tuple[int, int]


@dataclass
class ArchiveImport:
    root: Path
    report: ImportReport = field(default_factory=ImportReport)

    @classmethod
    def run(cls, root: Path) -> ImportReport:
        importer = cls(Path(root).resolve())
        importer._run()
        return importer.report

    def _run(self) -> None:
        rows = self._read_manifest()
        existing = set(Photo.objects.values_list("number", flat=True))

        for row in rows:
            self._import_row(row, existing)

    def _read_manifest(self) -> list[dict]:
        manifest = self.root / "manifest.csv"
        if not manifest.is_file():
            raise ArchiveError(_("manifest.csv not found"))

        with open(manifest, newline="", encoding="utf-8-sig") as f:
            reader = csv.DictReader(f)
            missing = REQUIRED_COLUMNS - set(reader.fieldnames or [])
            if missing:
                raise ArchiveError(
                    _("manifest.csv is missing columns: %(columns)s")
                    % {"columns": ", ".join(sorted(missing))}
                )
            return list(reader)

    def _import_row(self, row: dict, existing: set[int]) -> None:
        label = row["id"].strip()
        try:
            number = self._number(label)
            if number in existing:
                self.report.skipped.append(number)
                return
            self._create(number, label, row)
        except RowError as e:
            self.report.errors.append(f"{label}: {e}")
            return

        existing.add(number)
        self.report.created.append(number)

    @staticmethod
    def _number(label: str) -> int:
        if not label.isdigit():
            raise RowError(_("bad number"))
        return int(label)

    def _create(self, number: int, label: str, row: dict) -> None:
        status = row["status"].strip()
        if status not in Photo.Status.values:
            raise RowError(_("unknown status %(status)s") % {"status": status})

        paths = {"front": row["front"].strip(), "back": row["back"].strip()}
        sides = {side: self._derive(path) for side, path in paths.items() if path}
        if not sides:
            raise RowError(_("neither front nor back"))

        year, approximate, year_note = parse_year(row.get("year", ""))
        notes = "\n".join(t for t in [row.get("notes", "").strip(), year_note] if t)
        cover = sides.get("front") or sides["back"]

        with transaction.atomic():
            photo = Photo(
                number=number,
                batch=self._batch(row),
                status=status,
                web_width=cover.web_size[0],
                web_height=cover.web_size[1],
                width_cm=self._float(row.get("width_cm", "")),
                height_cm=self._float(row.get("height_cm", "")),
                year=year,
                year_approximate=approximate,
                notes=notes,
            )
            for side, derived in sides.items():
                self._attach(photo, side, derived, label)
            photo.save()

    def _derive(self, relative: str) -> Derived:
        path = self._inside(relative)
        data = path.read_bytes()
        try:
            with Image.open(io.BytesIO(data)) as img:
                img.load()
                upright = ImageOps.exif_transpose(img).convert("RGB")
        except (UnidentifiedImageError, OSError) as e:
            raise RowError(_("not an image: %(path)s") % {"path": relative}) from e

        web = upright.copy()
        web.thumbnail((WEB_SIZE, WEB_SIZE), Image.Resampling.LANCZOS)
        thumb = upright.copy()
        thumb.thumbnail((THUMB_SIZE, THUMB_SIZE), Image.Resampling.LANCZOS)

        return Derived(
            original=data,
            suffix=path.suffix.lower(),
            web=self._jpeg(web, 85),
            thumb=self._jpeg(thumb, 80),
            web_size=web.size,
        )

    def _inside(self, relative: str) -> Path:
        path = (self.root / relative).resolve()
        if not path.is_relative_to(self.root):
            raise RowError(_("file outside the archive: %(path)s") % {"path": relative})
        if not path.is_file() or path.suffix.lower() not in IMAGE_SUFFIXES:
            raise RowError(_("no file %(path)s") % {"path": relative})
        return path

    @staticmethod
    def _jpeg(img: Image.Image, quality: int) -> bytes:
        out = io.BytesIO()
        img.save(out, "JPEG", quality=quality, optimize=True, progressive=True)
        return out.getvalue()

    @staticmethod
    def _float(text: str) -> float:
        try:
            return float(text or 0)
        except ValueError:
            return 0.0

    def _attach(self, photo: Photo, side: str, derived: Derived, label: str):
        folder = f"photos/{label}"
        files = {
            side: (f"{side}{derived.suffix}", derived.original),
            f"{side}_web": (f"{side}_web.jpg", derived.web),
            f"{side}_thumb": (f"{side}_thumb.jpg", derived.thumb),
        }
        for attr, (name, data) in files.items():
            saved = default_storage.save(f"{folder}/{name}", ContentFile(data))
            setattr(photo, attr, saved)

    def _batch(self, row: dict) -> Batch:
        number = self._int(row["batch"], _("bad batch number"))
        batch, created = Batch.objects.get_or_create(
            number=number,
            defaults={
                "with_backs": row["batch_type"].strip() == "with backs",
                "scanned_at": self._scanned_at(row["scanned_at"]),
            },
        )
        if created:
            self._attach_previews(batch)
        return batch

    def _attach_previews(self, batch: Batch) -> None:
        folder = self.root / "raw" / f"batch_{batch.number:04d}"
        for side in ("front", "back"):
            preview = folder / f"{side}_preview.jpg"
            if not preview.is_file():
                continue
            name = f"batches/{batch.number:04d}/{side}_preview.jpg"
            saved = default_storage.save(name, ContentFile(preview.read_bytes()))
            setattr(batch, f"{side}_preview", saved)
        batch.save()

    @staticmethod
    def _int(text: str, error: str) -> int:
        try:
            return int(text)
        except ValueError as e:
            raise RowError(error) from e

    @staticmethod
    def _scanned_at(text: str) -> datetime:
        try:
            moment = datetime.fromisoformat(text.strip())
        except ValueError:
            return timezone.now()
        if timezone.is_naive(moment):
            return timezone.make_aware(moment)
        return moment
