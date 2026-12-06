from dataclasses import dataclass

from django.db import transaction

from ...users.models import User
from ..models import Person, Tag


@dataclass
class PersonMerge:
    """Two persons found to be one: `other`'s tags and member move to `kept`."""

    kept: Person
    other: Person

    @classmethod
    @transaction.atomic
    def run(cls, kept: Person, other: Person) -> bool:
        """Merge; False when `other`'s member lost their link (both were claimed)."""
        merge = cls(kept, other)
        merge._move_tags()
        moved = merge._move_member()
        other.delete()
        return moved

    def _move_tags(self):
        kept_tags = Tag.objects.filter(person=self.kept)
        both = Tag.objects.filter(
            person=self.other, photo__in=kept_tags.values("photo")
        )
        # a photo tagged with both keeps one tag, and a note where one was given
        notes = dict(
            both.exclude(position_note="").values_list("photo", "position_note")
        )
        for tag in kept_tags.filter(photo__in=list(notes), position_note=""):
            tag.position_note = notes[tag.photo_id]
            tag.save(update_fields=["position_note"])
        both.delete()
        Tag.objects.filter(person=self.other).update(person=self.kept)

    def _move_member(self) -> bool:
        members = User.objects.filter(person=self.other)
        if not members.exists():
            return True
        if User.objects.filter(person=self.kept).exists():
            return False
        members.update(person=self.kept)
        return True
