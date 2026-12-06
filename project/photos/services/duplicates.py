"""Near-identical photos: a difference hash per front, and merging a duplicate.

The hash (dHash) shrinks the front to 9×8 grey pixels and keeps, for each pair of
neighbours in a row, whether the left one is brighter: 64 bits that survive
resizing, recompression and small touch-ups. Two fronts whose hashes differ in at
most DUPLICATE_THRESHOLD bits (a setting) are flagged; nothing is hidden on a
flag alone.
"""

from collections.abc import Iterable
from dataclasses import dataclass

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from PIL import Image

from ...users.models import User
from ..models import Comment, Photo, Revision, Tag
from .revisions import RevisionRecord


def difference_hash(img: Image.Image) -> str:
    grey = img.convert("L").resize((9, 8), Image.Resampling.LANCZOS)
    pixels = grey.tobytes()
    bits = 0
    for row in range(8):
        for col in range(8):
            left = pixels[row * 9 + col]
            bits = bits << 1 | (left > pixels[row * 9 + col + 1])
    return f"{bits:016x}"


def distance(a: str, b: str) -> int:
    return (int(a, 16) ^ int(b, 16)).bit_count()


def closest(front_hash: str, others: Iterable[tuple[int, str]]) -> list[int]:
    """Numbers of the photos whose front looks like this one, closest first."""
    if not front_hash:
        return []
    most = settings.DUPLICATE_THRESHOLD
    near = [
        (gap, number)
        for number, other in others
        if other and (gap := distance(front_hash, other)) <= most
    ]
    return [number for _, number in sorted(near)]


def lookalikes(photo: Photo) -> list[int]:
    """Shown photos that look like this one, in one query."""
    others = (
        Photo.objects.not_hidden()
        .exclude(pk=photo.pk)
        .exclude(front_hash="")
        .values_list("number", "front_hash")
    )
    return closest(photo.front_hash, others) if photo.front_hash else []


@dataclass
class PhotoMerge:
    """`other` found to be a copy of `kept`: its tags, comments and revisions move
    to `kept`, its collections are added to `kept`'s, its year, place and
    description fill what `kept` lacks, and `other` is hidden. Nothing is
    deleted."""

    kept: Photo
    other: Photo

    @classmethod
    def run(cls, kept: Photo, other: Photo, author: User) -> bool:
        """Merge; False when either photo was hidden meanwhile."""
        with transaction.atomic():
            # both locked and read again: two merges at once must not hide both
            both = (
                Photo.objects.not_hidden()
                .select_for_update()
                .filter(pk__in=[kept.pk, other.pk])
            )
            if len(both) != 2:
                return False
            rows = {photo.pk: photo for photo in both}
            merge = cls(rows[kept.pk], rows[other.pk])
            # always a revision on `kept`, so its history's newest entry is its
            # own details, not a revision moved over from `other`
            photos = Photo.objects.filter(pk=kept.pk)
            with RevisionRecord.around(photos, author, always=True):
                merge._fill_details()
                merge._move_tags()
                kept.collections.add(*other.collections.all())
                Comment.objects.filter(photo=other).update(photo=kept)
                Revision.objects.filter(photo=other).update(photo=kept)
                Photo.objects.filter(pk=other.pk).update(hidden_at=timezone.now())
        return True

    def _fill_details(self):
        kept, other = self.kept, self.other
        if kept.year is None and other.year is not None:
            kept.year, kept.year_precision = other.year, other.year_precision
        kept.place_id = kept.place_id or other.place_id
        kept.description = kept.description or other.description
        kept.save(update_fields=Photo.DETAIL_FIELDS)

    def _move_tags(self):
        kept_tags = {tag.person_id: tag for tag in self.kept.tags.all()}
        moving, filled = [], []
        for tag in self.other.tags.all():
            mine = kept_tags.get(tag.person_id)
            if mine is None:
                moving.append(tag.pk)
            elif mine.position_note != (
                note := Tag.merged_note(mine.position_note, tag.position_note)
            ):
                mine.position_note = note
                filled.append(mine)
        Tag.objects.filter(pk__in=moving).update(photo=self.kept)
        Tag.objects.bulk_update(filled, ["position_note"])
