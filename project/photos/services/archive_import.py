"""Reads a scanner archive folder (manifest.csv, enhanced/, raw/) into Photos.

The site keeps only the touched-up copies in enhanced/; the manifest gives the
batch, status, year and notes. The same growing archive is imported again after
every scanning session: new rows come in, and a photo whose enhanced file has
changed gets the new image while its details stay.
"""

import csv
import hashlib
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path, PurePosixPath

from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.db import transaction
from django.utils import timezone
from django.utils.translation import gettext as _

from ..models import FIRST_PHOTO_YEAR, FIRST_UPLOAD_NUMBER, UPLOADS_BATCH, Batch, Photo
from .duplicates import closest
from .images import Derived, attach, derive

Precision = Photo.YearPrecision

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

EXACT_YEAR = re.compile(r"^(\d{4})$")
ABOUT_YEAR = re.compile(r"^(?:apie|~|c\.?|ca\.?)\s*(\d{4})$", re.IGNORECASE)
YEAR_SPAN = re.compile(r"^(\d{4})\s*[-–]\s*\d{4}$")
DECADE = re.compile(r"^(\d{3}0)\s*-?\s*(?:ieji|tieji|ais)$", re.IGNORECASE)


class ArchiveError(Exception):
    pass


def is_number(label: str) -> bool:
    """ASCII digits only: "²" passes isdigit() but int() refuses it."""
    return label.isascii() and label.isdigit()


class RowError(Exception):
    pass


class NoEnhancedCopyError(Exception):
    """The scanner has not touched up the photo's cover side yet: it waits."""


@dataclass
class ImportReport:
    created: list[int] = field(default_factory=list)
    skipped: list[int] = field(default_factory=list)
    updated: list[int] = field(default_factory=list)
    no_enhanced: list[int] = field(default_factory=list)
    no_enhanced_back: list[int] = field(default_factory=list)
    not_replaced: list[int] = field(default_factory=list)
    # (number, the number of the photo it looks like)
    lookalikes: list[tuple[int, int]] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    def summary(self) -> str:
        return _("Imported: %(created)s, skipped: %(skipped)s, errors: %(errors)s") % {
            "created": len(self.created),
            "skipped": len(self.skipped),
            "errors": len(self.errors),
        }

    def notices(self) -> list[str]:
        """One line for each kind of photo the administrator should know about."""
        kinds = [
            (self.updated, _("Updated: %(numbers)s")),
            (self.no_enhanced, _("Skipped, no enhanced copy: %(numbers)s")),
            (
                self.no_enhanced_back,
                _("Imported without the back, no enhanced copy: %(numbers)s"),
            ),
            (
                self.not_replaced,
                _("Not replaced, number belongs to an upload: %(numbers)s"),
            ),
        ]
        return [
            text % {"numbers": ", ".join(f"{n:04d}" for n in numbers)}
            for numbers, text in kinds
            if numbers
        ] + [
            f"{number:04d}: " + _("Looks like %(number)s") % {"number": f"{like:04d}"}
            for number, like in self.lookalikes
        ]


def parse_year(text: str, this_year: int) -> tuple[int | None, str, str]:
    """(year, precision, note) from the manifest's free-text year column; no
    year after this_year is one.

    The year stays None when the text is empty or not understood; text not
    understood is kept as a note so nothing typed at the scanner is lost.
    """
    text = text.strip()
    if not text:
        return None, Precision.EXACT, ""

    # a span has no precision of its own (Before Wave 1 4): its first year, about
    forms = [
        (EXACT_YEAR, Precision.EXACT),
        (ABOUT_YEAR, Precision.ABOUT),
        (YEAR_SPAN, Precision.ABOUT),
        (DECADE, Precision.DECADE),
    ]
    for pattern, precision in forms:
        if (match := pattern.match(text)) and (
            FIRST_PHOTO_YEAR <= int(match.group(1)) <= this_year
        ):
            return int(match.group(1)), precision, ""

    return None, Precision.EXACT, _("Year from scanning: %(text)s") % {"text": text}


@dataclass
class ArchiveImport:
    root: Path
    # the moment the import started: every row reads the clock here
    now: datetime
    report: ImportReport = field(default_factory=ImportReport)
    # photos whose front this import brought in, new or replaced
    new_fronts: set[int] = field(default_factory=set)
    # every batch by number, read once and added to as rows commit new ones
    batches: dict[int, Batch] = field(default_factory=dict)

    @classmethod
    def run(cls, root: Path) -> ImportReport:
        importer = cls(Path(root).resolve(), timezone.now())
        importer._run()
        return importer.report

    def _run(self) -> None:
        rows = self._read_manifest()
        existing = Photo.objects.in_bulk(field_name="number")
        self.batches = Batch.objects.in_bulk(field_name="number")

        for row in rows:
            self._import_row(row, existing)
            self._warn_lookalike(row, existing)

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

    def _import_row(self, row: dict, existing: dict[int, Photo]) -> None:
        label = row["id"].strip()
        try:
            number = self._number(label)
            if number >= FIRST_UPLOAD_NUMBER:
                self.report.not_replaced.append(number)
                return
            try:
                paths = self._enhanced_paths(row)
            except NoEnhancedCopyError:
                self.report.no_enhanced.append(number)
                return
            if row["back"].strip() and "back" not in paths:
                self.report.no_enhanced_back.append(number)
            if number in existing:
                self._update(existing[number], row, paths)
                return
            existing[number] = self._create(number, row, paths)
        except RowError as e:
            self.report.errors.append(f"{label}: {e}")
            return
        except OSError as e:
            self.report.errors.append(f"{label}: {e.strerror or e}")
            return

        self.report.created.append(number)

    def _warn_lookalike(self, row: dict, existing: dict[int, Photo]) -> None:
        """Name the shown photo a front just brought in looks like."""
        label = row["id"].strip()
        if not is_number(label):
            return
        number = int(label)
        if number not in self.new_fronts or number not in existing:
            return
        photo = existing[number]
        others = (
            (other.number, other.front_hash)
            for other in existing.values()
            if other.number != number and other.hidden_at is None
        )
        if like := closest(photo.front_hash, others):
            self.report.lookalikes.append((number, like[0]))

    def _enhanced_paths(self, row: dict) -> dict[str, str]:
        """enhanced/ paths of the sides the scanner made a touched-up copy of;
        NoEnhancedCopyError when the front (or a back-only row's back) has none
        yet: the photo waits for it. Only the file name is taken, so no path in the
        manifest reaches outside enhanced/."""
        named = {
            side: PurePosixPath(row[side].strip().replace("\\", "/")).name
            for side in Photo.SIDES
            if row[side].strip()
        }
        paths = {
            side: f"enhanced/{name}"
            for side, name in named.items()
            if (self.root / "enhanced" / name).is_file()
        }
        cover = "front" if "front" in named else "back"
        if named and cover not in paths:
            raise NoEnhancedCopyError
        return paths

    @staticmethod
    def _number(label: str) -> int:
        if not is_number(label):
            raise RowError(_("bad number"))
        return int(label)

    @staticmethod
    def _status(row: dict) -> str:
        status = row["status"].strip()
        if status not in Photo.Status.values:
            raise RowError(_("unknown status %(status)s") % {"status": status})
        return status

    def _create(self, number: int, row: dict, paths: dict[str, str]) -> Photo:
        status = self._status(row)

        sides = {side: self._derive(path) for side, path in paths.items()}
        if not sides:
            raise RowError(_("neither front nor back"))

        this_year = timezone.localtime(self.now).year
        year, precision, year_note = parse_year(row.get("year", ""), this_year)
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
                year_precision=precision,
                notes=notes,
            )
            for side, derived in sides.items():
                self._attach(photo, side, derived)
            photo.save()
        # only once committed: a batch made with a photo that failed is rolled back
        # with it, and the next row makes it again
        self.batches[photo.batch.number] = photo.batch
        return photo

    def _update(self, photo: Photo, row: dict, paths: dict[str, str]) -> None:
        """Swap in each side whose enhanced file differs from the stored one,
        keeping a copy of the old original in previous/ first, and take the
        manifest's status. Details, tags and comments stay."""
        status = self._status(row)
        changed = {}
        for side, relative in paths.items():
            data = self._inside(relative).read_bytes()
            if not self._same(getattr(photo, side).name, data):
                changed[side] = self._derived(relative, data)
        if not changed and status == photo.status:
            self.report.skipped.append(photo.number)
            return
        photo.status = status

        stamp = self.now.strftime("%Y%m%dT%H%M%S")
        for side in changed:
            self._keep_previous(photo, side, stamp)
        old = {side: getattr(photo, side).name for side in changed}
        for side, derived in changed.items():
            self._attach(photo, side, derived)
        # the side the gallery shows: the front, or the back of a back-only photo
        cover = "front" if photo.front else "back"
        if cover in changed:
            photo.web_width, photo.web_height = changed[cover].web_size
        photo.save(
            update_fields=[
                *[
                    f"{side}{part}"
                    for side in changed
                    for part in ("", "_web", "_thumb")
                ],
                "web_width",
                "web_height",
                "front_hash",
                "status",
            ]
        )
        # An original whose suffix changed is left under its old name until
        # the row points at the new one.
        for side, name in old.items():
            if name and name != getattr(photo, side).name:
                default_storage.delete(name)
        self.report.updated.append(photo.number)

    @staticmethod
    def _same(name: str, data: bytes) -> bool:
        """Whether the stored file holds data: sizes first, so an unchanged
        archive reads a stored original only when the sizes match."""
        if not name or not default_storage.exists(name):
            return False
        if default_storage.size(name) != len(data):
            return False
        with default_storage.open(name, "rb") as f:
            stored = f.read()
        return hashlib.sha256(stored).digest() == hashlib.sha256(data).digest()

    @staticmethod
    def _keep_previous(photo: Photo, side: str, stamp: str) -> None:
        """Copy the old original to previous/; it stays in place until replaced."""
        old = getattr(photo, side).name
        if not old or not default_storage.exists(old):
            return
        name = f"{photo.folder}/previous/{stamp}-{side}{PurePosixPath(old).suffix}"
        with default_storage.open(old, "rb") as f:
            default_storage.save(name, f)

    def _derive(self, relative: str) -> Derived:
        return self._derived(relative, self._inside(relative).read_bytes())

    def _derived(self, relative: str, data: bytes) -> Derived:
        try:
            return derive(data, PurePosixPath(relative).suffix.lower())
        except OSError as e:
            raise RowError(_("not an image: %(path)s") % {"path": relative}) from e

    def _inside(self, relative: str) -> Path:
        path = (self.root / relative).resolve()
        if not path.is_relative_to(self.root):
            raise RowError(_("file outside the archive: %(path)s") % {"path": relative})
        if not path.is_file() or path.suffix.lower() not in IMAGE_SUFFIXES:
            raise RowError(_("no file %(path)s") % {"path": relative})
        return path

    @staticmethod
    def _float(text: str) -> float:
        try:
            return float(text or 0)
        except ValueError:
            return 0.0

    def _attach(self, photo: Photo, side: str, derived: Derived) -> None:
        attach(photo, side, derived)
        if side == "front":
            self.new_fronts.add(photo.number)

    def _batch(self, row: dict) -> Batch:
        number = self._int(row["batch"], _("bad batch number"))
        if number >= UPLOADS_BATCH:
            raise RowError(_("bad batch number"))
        if number in self.batches:
            return self.batches[number]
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
        for side in Photo.SIDES:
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

    def _scanned_at(self, text: str) -> datetime:
        try:
            moment = datetime.fromisoformat(text.strip())
        except ValueError:
            return self.now
        if timezone.is_naive(moment):
            return timezone.make_aware(moment)
        return moment
