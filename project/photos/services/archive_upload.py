"""Unpacks an uploaded zip of the scanner archive for ArchiveImport.

Only what the site uses is unpacked: manifest.csv, enhanced/ and the batch
previews. The untouched photos (photos/) and the full-bed scans
(raw/batch_*/front.png) stay on the scanning PC.
"""

import shutil
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from django.conf import settings
from django.core.files.uploadedfile import UploadedFile
from django.utils.translation import gettext as _

from .archive_import import ArchiveImport, ImportReport


class UploadError(Exception):
    pass


@dataclass
class ArchiveUnpack:
    upload: object
    dest: Path

    @classmethod
    def run(cls, upload, dest: Path) -> Path:
        """Unpack upload into dest and return the folder holding manifest.csv."""
        return cls(upload, dest)._run()

    def _run(self) -> Path:
        try:
            archive = zipfile.ZipFile(self.upload)
        except zipfile.BadZipFile as e:
            raise UploadError(_("Not a zip file")) from e

        with archive:
            members = [
                (m, self._safe(m.filename))
                for m in archive.infolist()
                if not m.is_dir()
            ]
            manifests = [p for _, p in members if p.name == "manifest.csv"]
            if len(manifests) != 1:
                raise UploadError(_("The zip file must hold exactly one manifest.csv"))

            root = manifests[0].parent
            wanted = [
                (m, p)
                for m, p in members
                if p.is_relative_to(root) and self._wanted(p.relative_to(root))
            ]
            if sum(m.file_size for m, _ in wanted) > settings.ARCHIVE_UPLOAD_MAX_BYTES:
                raise UploadError(_("The zip file is too big"))

            for member, path in wanted:
                target = self.dest.joinpath(*path.parts)
                target.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(member) as src, open(target, "wb") as out:
                    shutil.copyfileobj(src, out)

        return self.dest.joinpath(*root.parts)

    @staticmethod
    def _wanted(inside: PurePosixPath) -> bool:
        if inside.parts == ("manifest.csv",):
            return True
        if inside.parts[:1] == ("enhanced",):
            return True
        return inside.parts[:1] == ("raw",) and inside.name.endswith("_preview.jpg")

    @staticmethod
    def _safe(name: str) -> PurePosixPath:
        path = PurePosixPath(name)
        if path.is_absolute() or ".." in path.parts or ":" in name:
            raise UploadError(_("Bad path in the zip file: %(name)s") % {"name": name})
        return path


@dataclass
class ArchiveUpload:
    """A scanner archive's zip, unpacked into a folder that goes away after, and
    imported. UploadError or ArchiveError says why it was refused."""

    @classmethod
    def run(cls, archive: UploadedFile) -> ImportReport:
        with tempfile.TemporaryDirectory() as folder:
            root = ArchiveUnpack.run(archive, Path(folder))
            return ArchiveImport.run(root)
