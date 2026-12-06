from dataclasses import dataclass

from ...users.models import User
from ..models import Photo, Tag
from .revisions import RevisionRecord


@dataclass
class TagRemoval:
    """A tag taken off its photo, recorded as a revision of the photo."""

    tag: Tag

    @classmethod
    def run(cls, tag: Tag, author: User) -> None:
        with RevisionRecord.around(Photo.objects.filter(pk=tag.photo_id), author):
            tag.delete()
