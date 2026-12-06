from dataclasses import dataclass
from datetime import datetime

from django.db import transaction

from ...users.models import User
from ..models import Comment, Photo, Revision, Tag
from .revisions import RevisionRecord


@dataclass
class PhotoMerge:
    """`other` found to be a copy of `kept`: its tags, comments and revisions move
    to `kept`, its collections are added to `kept`'s, its year, place and
    description fill what `kept` lacks, and `other` is hidden. Nothing is
    deleted."""

    kept: Photo
    other: Photo

    @classmethod
    def run(cls, kept: Photo, other: Photo, author: User, now: datetime) -> bool:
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
                Photo.objects.filter(pk=other.pk).update(hidden_at=now)
        return True

    def _fill_details(self) -> None:
        kept, other = self.kept, self.other
        if kept.year is None and other.year is not None:
            kept.year, kept.year_precision = other.year, other.year_precision
        kept.place_id = kept.place_id or other.place_id
        kept.description = kept.description or other.description
        kept.save(update_fields=Photo.DETAIL_FIELDS)

    def _move_tags(self) -> None:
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
