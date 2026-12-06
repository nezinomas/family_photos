"""A photo a member adds through the site, read in photo_file.py, numbered from
9001 and shown at once (Before Wave 1 9, 10)."""

from dataclasses import dataclass
from datetime import datetime

from django.core.files.storage import default_storage
from django.db import IntegrityError, transaction
from django.db.models import Max

from ..models import FIRST_UPLOAD_NUMBER, UPLOADS_BATCH, Batch, Photo
from .images import Derived, attach


def _clear(folder: str) -> None:
    """Remove the files an earlier failed upload left under a number now reused,
    so its back cannot show on a photo that has none."""
    try:
        _, names = default_storage.listdir(folder)
    except FileNotFoundError:
        return
    for name in names:
        default_storage.delete(f"{folder}/{name}")


@dataclass
class PhotoUpload:
    # a front, and a back where there is one
    sides: dict[str, Derived]
    phone: bool
    now: datetime

    @classmethod
    def run(cls, sides: dict[str, Derived], phone: bool, now: datetime) -> Photo:
        upload = cls(sides, phone, now)
        try:
            return upload._save()
        except IntegrityError:
            # another member took the number a moment ago
            return upload._save()

    @transaction.atomic
    def _save(self) -> Photo:
        batch, _ = Batch.objects.get_or_create(
            number=UPLOADS_BATCH, defaults={"with_backs": True, "scanned_at": self.now}
        )
        photo = Photo(
            number=self._next_number(),
            batch=batch,
            status=Photo.Status.OK if "back" in self.sides else Photo.Status.FRONT_ONLY,
            source=Photo.Source.PHONE if self.phone else Photo.Source.UPLOAD,
            web_width=self.sides["front"].web_size[0],
            web_height=self.sides["front"].web_size[1],
            published=True,
            shown_at=self.now,
        )
        # the row first: its number is claimed before any file is written under it
        photo.save()
        _clear(photo.folder)
        for side, derived in self.sides.items():
            attach(photo, side, derived)
        photo.save()
        return photo

    @staticmethod
    def _next_number() -> int:
        last = Photo.objects.filter(number__gte=FIRST_UPLOAD_NUMBER).aggregate(
            Max("number")
        )["number__max"]
        return (last or FIRST_UPLOAD_NUMBER - 1) + 1
