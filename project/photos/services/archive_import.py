"""Reads a scanner archive folder (manifest.csv, enhanced/, raw/) into Photos.

The site keeps only the touched-up copies in enhanced/; the manifest gives the
batch, status, year and notes. The same growing archive is imported again after
every scanning session: new rows come in, and a photo whose enhanced file has
changed gets the new image while its details stay.
"""

import hashlib
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path, PurePosixPath

from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.db import transaction
from django.utils import timezone
from django.utils.translation import gettext as _

from ..models import FIRST_UPLOAD_NUMBER, Batch, Photo
from ..numbers import label
from .duplicates import FrontIndex
from .images import Derived, attach, derive
from .manifest import (
    ManifestRow,
    RowError,
    UnreadValueError,
    parse_year,
    read_manifest,
)

IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".tif", ".tiff"}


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
    # a value left empty or replaced because it could not be read, by its row
    unread: list[str] = field(default_factory=list)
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
        listed = [
            text % {"numbers": ", ".join(label(n) for n in numbers)}
            for numbers, text in kinds
            if numbers
        ]
        alike = [
            f"{label(number)}: " + _("Looks like %(number)s") % {"number": label(like)}
            for number, like in self.lookalikes
        ]
        return listed + alike + self.unread


@dataclass
class ArchiveImport:
    root: Path
    # the moment the import started: every row reads the clock here
    now: datetime
    report: ImportReport = field(default_factory=ImportReport)
    # every batch by number, read once and added to as rows commit new ones
    batches: dict[int, Batch] = field(default_factory=dict)
    # every photo by number, added to as rows make new ones
    photos: dict[int, Photo] = field(default_factory=dict)
    # the fronts members may be shown, to name the one a new front looks like
    fronts: FrontIndex = field(default_factory=FrontIndex)
    # the row's unread values, named in the report only once the row commits
    unread: list[str] = field(default_factory=list)

    @classmethod
    def run(cls, root: Path, now: datetime) -> ImportReport:
        importer = cls(Path(root).resolve(), now)
        importer._run()
        return importer.report

    def _run(self) -> None:
        rows = read_manifest(self.root)
        self.photos = Photo.objects.in_bulk(field_name="number")
        self.batches = Batch.objects.in_bulk(field_name="number")
        self.fronts = FrontIndex(
            (photo.number, photo.front_hash)
            for photo in self.photos.values()
            if photo.hidden_at is None
        )
        for row in rows:
            self._import_row(row)

    def _import_row(self, row: ManifestRow) -> None:
        self.unread = []
        try:
            number = row.number
            if number >= FIRST_UPLOAD_NUMBER:
                self.report.not_replaced.append(number)
                return
            try:
                paths = self._enhanced_paths(row)
            except NoEnhancedCopyError:
                self.report.no_enhanced.append(number)
                return
            if row.back and "back" not in paths:
                self.report.no_enhanced_back.append(number)
            if number in self.photos:
                self._update(self.photos[number], row, paths)
                return
            self.photos[number] = self._create(number, row, paths)
            self.report.created.append(number)
            self.report.unread += self.unread
        except RowError as e:
            self.report.errors.append(f"{row.label}: {e}")
        except OSError as e:
            self.report.errors.append(f"{row.label}: {e.strerror or e}")

    def _enhanced_paths(self, row: ManifestRow) -> dict[str, str]:
        """enhanced/ paths of the sides the scanner made a touched-up copy of;
        NoEnhancedCopyError when the front (or a back-only row's back) has none
        yet: the photo waits for it."""
        named = row.file_names
        paths = {
            side: f"enhanced/{name}"
            for side, name in named.items()
            if (self.root / "enhanced" / name).is_file()
        }
        cover = "front" if "front" in named else "back"
        if named and cover not in paths:
            raise NoEnhancedCopyError
        return paths

    def _create(self, number: int, row: ManifestRow, paths: dict[str, str]) -> Photo:
        status = row.checked_status
        sides = {side: self._derive(path) for side, path in paths.items()}
        if not sides:
            raise RowError(_("neither front nor back"))

        this_year = timezone.localtime(self.now).year
        year, precision, year_note = parse_year(row.year, this_year)
        notes = "\n".join(text for text in [row.notes, year_note] if text)
        cover = sides.get("front") or sides["back"]

        with transaction.atomic():
            photo = Photo(
                number=number,
                batch=self._batch(row),
                status=status,
                web_width=cover.web_size[0],
                web_height=cover.web_size[1],
                width_cm=self._read(row, lambda: row.width, 0.0),
                height_cm=self._read(row, lambda: row.height, 0.0),
                year=year,
                year_precision=precision,
                notes=notes,
            )
            for side, derived in sides.items():
                attach(photo, side, derived)
            photo.save()
        # only once committed: a batch made with a photo that failed is rolled back
        # with it, and the next row makes it again
        self.batches[photo.batch.number] = photo.batch
        if "front" in sides:
            self._warn_lookalike(photo)
        return photo

    def _update(self, photo: Photo, row: ManifestRow, paths: dict[str, str]) -> None:
        """Swap in each side whose enhanced file differs from the stored one,
        keeping a copy of the old original in previous/ first, and take the
        manifest's status. Details, tags and comments stay."""
        status = row.checked_status
        changed = {}
        for side, relative in paths.items():
            data = self._inside(relative).read_bytes()
            if not _holds(photo.original(side).name, data):
                changed[side] = self._derived(relative, data)
        if not changed and status == photo.status:
            self.report.skipped.append(photo.number)
            return
        photo.status = status

        stamp = self.now.strftime("%Y%m%dT%H%M%S")
        for side in changed:
            _keep_previous(photo, side, stamp)
        old = {side: photo.original(side).name for side in changed}
        for side, derived in changed.items():
            attach(photo, side, derived)
        # the side the gallery shows: the front, or the back of a back-only photo
        cover = "front" if photo.front else "back"
        if cover in changed:
            photo.web_width, photo.web_height = changed[cover].web_size
        photo.save(
            update_fields=[
                *[name for side in changed for name in Photo.side_fields(side)],
                "web_width",
                "web_height",
                "front_hash",
                "status",
            ]
        )
        # An original whose suffix changed is left under its old name until
        # the row points at the new one.
        for side, name in old.items():
            if name and name != photo.original(side).name:
                default_storage.delete(name)
        self.report.updated.append(photo.number)
        if "front" in changed:
            self._warn_lookalike(photo)

    def _warn_lookalike(self, photo: Photo) -> None:
        """Name the shown photo a front just brought in looks like; a later row's
        new front is compared with this one in its turn."""
        if like := self.fronts.like(photo.front_hash, photo.number):
            self.report.lookalikes.append((photo.number, like[0]))
        if photo.hidden_at is None:
            self.fronts.add(photo.number, photo.front_hash)

    def _read[T](self, row: ManifestRow, value: Callable[[], T], default: T) -> T:
        """An optional value of the row; the default, named in the report once
        the row commits, when it cannot be read."""
        try:
            return value()
        except UnreadValueError as e:
            self.unread.append(f"{row.label}: {e}")
            return default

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

    def _batch(self, row: ManifestRow) -> Batch:
        number = row.batch_number
        if number in self.batches:
            return self.batches[number]
        batch, created = Batch.objects.get_or_create(
            number=number,
            defaults={
                "with_backs": row.with_backs,
                # no time written is no time to name
                "scanned_at": self._read(row, lambda: row.scanned, self.now)
                if row.scanned_at
                else self.now,
            },
        )
        if created:
            batch.front_preview = self._preview(batch, "front")
            batch.back_preview = self._preview(batch, "back")
            batch.save()
        return batch

    def _preview(self, batch: Batch, side: str) -> str:
        """The scanner's preview of a batch's side, stored; "" when it made none."""
        name = f"{side}_preview.jpg"
        preview = self.root / "raw" / f"batch_{batch.label}" / name
        if not preview.is_file():
            return ""
        stored = f"batches/{batch.label}/{name}"
        return default_storage.save(stored, ContentFile(preview.read_bytes()))


def _holds(name: str, data: bytes) -> bool:
    """Whether the stored file holds data: sizes first, so an unchanged archive
    reads a stored original only when the sizes match."""
    if not name or not default_storage.exists(name):
        return False
    if default_storage.size(name) != len(data):
        return False
    with default_storage.open(name, "rb") as f:
        stored = f.read()
    return hashlib.sha256(stored).digest() == hashlib.sha256(data).digest()


def _keep_previous(photo: Photo, side: str, stamp: str) -> None:
    """Copy the old original to previous/; it stays in place until replaced."""
    old = photo.original(side).name
    if not old or not default_storage.exists(old):
        return
    name = f"{photo.folder}/previous/{stamp}-{side}{PurePosixPath(old).suffix}"
    with default_storage.open(old, "rb") as f:
        default_storage.save(name, f)
