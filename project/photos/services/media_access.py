import mimetypes
from dataclasses import dataclass
from pathlib import PurePosixPath

from ...users.models import User
from ..models import Photo
from ..numbers import is_number
from .model_services import PhotoModelService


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
        if parts[0] != "photos" or not is_number(parts[1]):
            return False
        if parts[2].casefold() == "previous" and not user.is_staff:
            return False
        return PhotoModelService(user).shows(int(parts[1]))


@dataclass(frozen=True)
class MediaFile:
    """How a stored file is sent: its type, and whether it downloads."""

    path: str

    @property
    def content_type(self) -> str:
        return mimetypes.guess_type(self.path)[0] or "application/octet-stream"

    @property
    def download_name(self) -> str:
        """The name a photo's full-size side downloads under, its number first;
        "" for a copy the page shows."""
        file = PurePosixPath(self.path)
        if file.stem not in Photo.SIDES:
            return ""
        number = file.parts[1]
        return f"{number}-{file.name}"
