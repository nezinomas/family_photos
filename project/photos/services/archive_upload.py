"""Unpacks an uploaded zip of the scanner archive for ArchiveImport.

Only what the site uses is unpacked: manifest.csv, photos/ and the batch
previews. The full-bed scans (raw/batch_*/front.png) stay on the scanning PC.
"""

import shutil
import zipfile
from pathlib import Path, PurePosixPath

from django.conf import settings
from django.utils.translation import gettext as _


class UploadError(Exception):
    pass


def _wanted(path: PurePosixPath, root: PurePosixPath) -> bool:
    inside = path.relative_to(root).parts
    if inside == ("manifest.csv",):
        return True
    if inside[:1] == ("photos",):
        return True
    return inside[:1] == ("raw",) and path.name.endswith("_preview.jpg")


def _safe(name: str) -> PurePosixPath:
    path = PurePosixPath(name)
    if path.is_absolute() or ".." in path.parts or ":" in name:
        raise UploadError(_("Bad path in the zip file: %(name)s") % {"name": name})
    return path


def extract_archive(upload, dest: Path) -> Path:
    """Unpack upload into dest and return the folder holding manifest.csv."""
    try:
        archive = zipfile.ZipFile(upload)
    except zipfile.BadZipFile as e:
        raise UploadError(_("Not a zip file")) from e

    with archive:
        members = [(m, _safe(m.filename)) for m in archive.infolist() if not m.is_dir()]
        manifests = [p for _, p in members if p.name == "manifest.csv"]
        if len(manifests) != 1:
            raise UploadError(_("The zip file must hold exactly one manifest.csv"))

        root = manifests[0].parent
        wanted = [
            (m, p) for m, p in members if p.is_relative_to(root) and _wanted(p, root)
        ]
        if sum(m.file_size for m, _ in wanted) > settings.ARCHIVE_UPLOAD_MAX_BYTES:
            raise UploadError(_("The zip file is too big"))

        for member, path in wanted:
            target = dest.joinpath(*path.parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(member) as src, open(target, "wb") as out:
                shutil.copyfileobj(src, out)

    return dest.joinpath(*root.parts)
