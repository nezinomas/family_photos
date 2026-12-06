import json
from dataclasses import dataclass

from ...users.models import User
from ..models import Person, Photo, Revision, Tag
from .revisions import RevisionRecord


@dataclass
class PersonMerge:
    """Two persons found to be one: `other`'s tags and member move to `kept`."""

    kept: Person
    other: Person

    @classmethod
    def run(cls, kept: Person, other: Person, author: User) -> bool:
        """Merge, recorded as a revision on each photo `other` was on; False when
        `other`'s member lost their link (both were claimed)."""
        merge = cls(kept, other)
        with RevisionRecord.around(Photo.objects.filter(tags__person=other), author):
            merge._move_tags()
            merge._rename_in_revisions()
            moved = merge._move_member()
            other.delete()
        return moved

    def _move_tags(self) -> None:
        kept_tags = Tag.objects.filter(person=self.kept)
        both = Tag.objects.filter(
            person=self.other, photo__in=kept_tags.values("photo")
        )
        # a photo tagged with both keeps one tag, and a note where one was given
        notes = dict(both.values_list("photo", "position_note"))
        filled = []
        for tag in kept_tags.filter(photo__in=list(notes)):
            note = Tag.merged_note(tag.position_note, notes[tag.photo_id])
            if note != tag.position_note:
                tag.position_note = note
                filled.append(tag)
        Tag.objects.bulk_update(filled, ["position_note"])
        both.delete()
        Tag.objects.filter(person=self.other).update(person=self.kept)

    def _rename_in_revisions(self) -> None:
        """Snapshots name `kept` where they named `other`, so a restore does not
        bring the merged-away name back."""
        # a snapshot is stored as json.dumps writes it, non-ASCII letters escaped
        written = Revision.objects.filter(
            snapshot__icontains=json.dumps(self.other.name)
        )
        revisions = list(written)
        for revision in revisions:
            notes = dict(revision.snapshot["tags"])
            if self.other.name not in notes:
                continue
            moved = notes.pop(self.other.name)
            notes[self.kept.name] = Tag.merged_note(
                notes.get(self.kept.name, ""), moved
            )
            revision.snapshot["tags"] = sorted(
                [name, note] for name, note in notes.items()
            )
        Revision.objects.bulk_update(revisions, ["snapshot"])

    def _move_member(self) -> bool:
        members = User.objects.filter(person=self.other)
        if not members.exists():
            return True
        if User.objects.filter(person=self.kept).exists():
            return False
        members.update(person=self.kept)
        return True
