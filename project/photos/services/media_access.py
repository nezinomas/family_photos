from dataclasses import dataclass
from pathlib import PurePosixPath

from ...users.models import User
from ..models import Photo


@dataclass
class MediaAccess:
    """Whether a member may have a stored file: a photo's files only while they
    may see the photo, its earlier originals and the batch previews only for
    administrators."""

    @classmethod
    def allows(cls, user: User, path: str) -> bool:
        parts = PurePosixPath(path).parts
        if len(parts) < 3 or ".." in parts or "\\" in path:
            return False
        if parts[0] == "batches":
            return user.is_staff
        # plain ASCII digits: int() cannot read "²", which isdigit() lets through
        if parts[0] != "photos" or not (parts[1].isascii() and parts[1].isdigit()):
            return False
        if parts[2].casefold() == "previous" and not user.is_staff:
            return False
        return Photo.objects.visible_to(user).filter(number=int(parts[1])).exists()
