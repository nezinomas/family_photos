import tempfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from django.core.files.uploadedfile import UploadedFile

from .archive_import import ArchiveImport, ImportReport
from .archive_unpack import ArchiveUnpack


@dataclass
class ArchiveUpload:
    """A scanner archive's zip, unpacked into a folder that goes away after, and
    imported. UploadError or ArchiveError says why it was refused."""

    @classmethod
    def run(cls, archive: UploadedFile, now: datetime) -> ImportReport:
        with tempfile.TemporaryDirectory() as folder:
            root = ArchiveUnpack.run(archive, Path(folder))
            return ArchiveImport.run(root, now)
