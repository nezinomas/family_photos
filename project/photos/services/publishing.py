from dataclasses import dataclass
from datetime import datetime

from django.db import transaction

from ..models import Batch, Photo


@dataclass
class BatchPublication:
    """A batch released to members: each photo not hidden records when it was
    first shown."""

    @classmethod
    def run(cls, batch: Batch, now: datetime) -> None:
        photos = batch.photos
        with transaction.atomic():
            photos.update(published=True)
            photos.not_hidden().filter(shown_at__isnull=True).update(shown_at=now)


@dataclass
class PhotoVisibility:
    """One photo hidden, or shown again; shown in a published batch for the first
    time, it records when."""

    @classmethod
    def run(cls, photo: Photo, now: datetime) -> None:
        row = Photo.objects.filter(pk=photo.pk)
        # conditional updates, so a batch published meanwhile keeps its shown_at
        with transaction.atomic():
            if photo.hidden_at:
                row.update(hidden_at=None)
                row.shown().filter(shown_at__isnull=True).update(shown_at=now)
            else:
                row.update(hidden_at=now)
