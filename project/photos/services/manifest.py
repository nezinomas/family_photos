"""The scanner archive's manifest.csv: its rows, and the free-text year column."""

import csv
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path, PurePosixPath

from django.utils import timezone
from django.utils.translation import gettext as _

from ..models import FIRST_PHOTO_YEAR, UPLOADS_BATCH, Photo
from ..numbers import is_number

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
# batch_type of a batch scanned with the backs of its prints
WITH_BACKS = "with backs"

EXACT_YEAR = re.compile(r"^(\d{4})$")
ABOUT_YEAR = re.compile(r"^(?:apie|~|c\.?|ca\.?)\s*(\d{4})$", re.IGNORECASE)
YEAR_SPAN = re.compile(r"^(\d{4})\s*[-–]\s*\d{4}$")
DECADE = re.compile(r"^(\d{3}0)\s*-?\s*(?:ieji|tieji|ais)$", re.IGNORECASE)


class ArchiveError(Exception):
    pass


class RowError(Exception):
    pass


class UnreadValueError(ValueError):
    """An optional value the import cannot read: it is named in the report."""

    def __init__(self, column: str, text: str) -> None:
        super().__init__(
            _("could not read %(column)s: %(text)s") % {"column": column, "text": text}
        )


def read_manifest(root: Path) -> list["ManifestRow"]:
    manifest = root / "manifest.csv"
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
        return [ManifestRow.read(raw) for raw in reader]


@dataclass(frozen=True)
class ManifestRow:
    """One row, each value stripped; an optional column left out is ""."""

    label: str
    batch: str
    batch_type: str
    front: str
    back: str
    status: str
    scanned_at: str
    year: str
    notes: str
    width_cm: str
    height_cm: str

    @classmethod
    def read(cls, raw: dict[str, str | None]) -> "ManifestRow":
        # a short line leaves its last columns None
        def value(column: str) -> str:
            return (raw.get(column) or "").strip()

        return cls(
            label=value("id"),
            batch=value("batch"),
            batch_type=value("batch_type"),
            front=value("front"),
            back=value("back"),
            status=value("status"),
            scanned_at=value("scanned_at"),
            year=value("year"),
            notes=value("notes"),
            width_cm=value("width_cm"),
            height_cm=value("height_cm"),
        )

    @property
    def number(self) -> int:
        if not is_number(self.label):
            raise RowError(_("bad number"))
        return int(self.label)

    @property
    def batch_number(self) -> int:
        if not is_number(self.batch) or int(self.batch) >= UPLOADS_BATCH:
            raise RowError(_("bad batch number"))
        return int(self.batch)

    @property
    def with_backs(self) -> bool:
        return self.batch_type == WITH_BACKS

    @property
    def checked_status(self) -> str:
        if self.status not in Photo.Status.values:
            raise RowError(_("unknown status %(status)s") % {"status": self.status})
        return self.status

    @property
    def file_names(self) -> dict[str, str]:
        """The file name of each side the row names; only the name, so no path in
        the manifest reaches outside the archive's folders."""
        sides = {"front": self.front, "back": self.back}
        return {
            side: PurePosixPath(path.replace("\\", "/")).name
            for side, path in sides.items()
            if path
        }

    @property
    def scanned(self) -> datetime:
        """When the batch was scanned; UnreadValueError when the text is no time."""
        try:
            moment = datetime.fromisoformat(self.scanned_at)
        except ValueError:
            raise UnreadValueError("scanned_at", self.scanned_at) from None
        if timezone.is_naive(moment):
            return timezone.make_aware(moment)
        return moment

    @property
    def width(self) -> float:
        return _size("width_cm", self.width_cm)

    @property
    def height(self) -> float:
        return _size("height_cm", self.height_cm)


def _size(column: str, text: str) -> float:
    """A print's size in cm; 0 when none is given, UnreadValueError when the text
    is no number."""
    try:
        return float(text or 0)
    except ValueError:
        raise UnreadValueError(column, text) from None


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
