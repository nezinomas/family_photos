from dataclasses import dataclass

from ...users.models import User
from ..models import Photo
from .photo_details import PhotoDetails, PhotoDetailsSave, Seen
from .revisions import RevisionRecord


@dataclass
class PhotoDetailsEdit:
    """A member's edit of a photo's details, kept as a revision of the photo."""

    @classmethod
    def run(cls, photo: Photo, details: PhotoDetails, seen: Seen, author: User) -> None:
        with RevisionRecord.around(Photo.objects.filter(pk=photo.pk), author):
            PhotoDetailsSave.run(photo, details, seen)
