"""A photo file a member sends, read from its content and stripped of where it
was taken and whose camera took it.

A JPEG keeps its coded image as it came, so the original is not compressed
again: its EXIF is written anew without the GPS block, the owner's name, serial
numbers and the maker's block, and the other segments that can hold a location
go. A HEIC is stored converted to JPEG.
"""

import io
import struct

from django.conf import settings
from PIL import Image
from pillow_heif import register_heif_opener

from .images import Derived, derive, upright_rgb

register_heif_opener()


GPS = 0x8825
ORIENTATION = 0x0112
EXIF_IFD = 0x8769
# tags that name who owns the camera or which camera it is; orientation and
# date stay
ARTIST = 0x013B
COPYRIGHT = 0x8298  # a camera set up with its owner writes their name here too
# what Windows' Properties writes: comments, author and subject
WINDOWS_TAGS = (0x9C9C, 0x9C9D, 0x9C9F)
CAMERA_SERIAL = 0xC62F
NAMING_TAGS = (ARTIST, COPYRIGHT, CAMERA_SERIAL, *WINDOWS_TAGS)
NAMING_EXIF_TAGS = (
    0x927C,  # MakerNote: the maker's own block, serial numbers among it
    0xA420,  # an id the camera gives each picture, from its serial on some
    0xA430,  # camera owner
    0xA431,  # body serial number
    0xA435,  # lens serial number
)
# a JPEG segment holds 65535 bytes, its length included
MAX_EXIF = 0xFFFF - 2
START = b"\xff\xd8"
END = b"\xff\xd9"
SCAN = 0xDA
APP1 = 0xE1
# markers with no length after them: the restarts inside a scan, and TEM
RESTARTS = range(0xD0, 0xD8)
TEM = 0x01
# APPn segments kept: JFIF, the colour profile and Adobe's colour transform. XMP,
# IPTC, a phone's multi-picture index and maker blocks can carry a location.
KEPT_APPS = ((0xE0, b"JFIF\0"), (0xE2, b"ICC_PROFILE\0"), (0xEE, b"Adobe"))
# the segments that describe the image (frame, tables, restart interval); any
# other marker is left out, so an unknown one cannot carry anything through
IMAGE_MARKERS = {*range(0xC0, 0xD0)} - {0xC8} | {0xDB, 0xDC, 0xDD}


class NotAPhotoError(Exception):
    pass


def read(data: bytes) -> Derived:
    """A JPEG or HEIC side, ready to save; NotAPhotoError for anything else."""
    try:
        with Image.open(io.BytesIO(data)) as img:
            kind = img.format
            if img.width * img.height > settings.PHOTO_MAX_PIXELS:
                raise NotAPhotoError
            img.verify()
        if kind in ("JPEG", "MPO"):
            original = jpeg_without_location(data)
        elif kind == "HEIF":
            original = _heic_as_jpeg(data)
        else:
            raise NotAPhotoError
        return derive(original, ".jpg")
    except (
        OSError,
        ValueError,
        IndexError,
        SyntaxError,
        TypeError,
        struct.error,
        # libheif refuses what passes its security limits
        RuntimeError,
        Image.DecompressionBombError,
    ) as e:
        raise NotAPhotoError from e


def jpeg_without_location(data: bytes) -> bytes:
    """The JPEG's segments up to its end, the EXIF without its GPS block, and the
    APPn segments that can hold a location left out. Anything after the end (a
    phone's second image, with its own EXIF) is dropped."""
    if not data.startswith(START):
        raise ValueError("no JPEG start")
    out = [START]
    at = 2
    while True:
        if data[at] != 0xFF:
            raise ValueError("no marker")
        marker = data[at + 1]
        if marker == 0xFF:  # fill byte before a marker
            at += 1
            continue
        if marker == END[1]:
            out.append(END)
            return b"".join(out)
        if marker in RESTARTS or marker == TEM:
            out.append(data[at : at + 2])
            at += 2
            continue
        length = int.from_bytes(data[at + 2 : at + 4], "big")
        segment = data[at : at + 2 + length]
        if len(segment) != 2 + length:
            raise ValueError("cut short")
        at += 2 + length
        if marker == SCAN:
            stop = _scan_end(data, at)
            out.append(segment + data[at:stop])
            at = stop
        elif marker == APP1 and segment[4:10] == b"Exif\0\0":
            out.append(_exif_without_gps(segment[10:]))
        elif marker in IMAGE_MARKERS or any(
            marker == m and segment[4:].startswith(p) for m, p in KEPT_APPS
        ):
            out.append(segment)


def _scan_end(data: bytes, at: int) -> int:
    """Where a scan's coded data ends: the first marker that is not a stuffed
    0xFF00 or a restart marker."""
    while True:
        at = data.index(b"\xff", at)
        following = data[at + 1]
        if following == 0x00 or following in RESTARTS:
            at += 2
        else:
            return at


def _exif_without_gps(tiff: bytes) -> bytes:
    """The APP1 segment again, without GPS; none when the EXIF cannot be read,
    which costs only the orientation."""
    exif = Image.Exif()
    try:
        exif.load(tiff)
        # tobytes starts with the "Exif\0\0" header itself
        payload = exif_without_names(exif)
    except Exception:  # a maker's odd EXIF is not worth a refusal
        return b""
    return bytes([0xFF, APP1]) + (len(payload) + 2).to_bytes(2, "big") + payload


def exif_without_names(exif: Image.Exif) -> bytes:
    """EXIF without its GPS block, owner and serial numbers; only the
    orientation when the rest would not fit one JPEG segment, so the copies
    still turn the right way up."""
    exif.pop(GPS, None)
    for tag in NAMING_TAGS:
        exif.pop(tag, None)
    if EXIF_IFD in exif:
        # tobytes writes the IFD get_ifd hands out
        details = exif.get_ifd(EXIF_IFD)
        for tag in NAMING_EXIF_TAGS:
            details.pop(tag, None)
    data = exif.tobytes()
    if len(data) <= MAX_EXIF:
        return data
    upright = Image.Exif()
    if ORIENTATION in exif:
        upright[ORIENTATION] = exif[ORIENTATION]
    return upright.tobytes()


def _heic_as_jpeg(data: bytes) -> bytes:
    with Image.open(io.BytesIO(data)) as img:
        img.load()
        icc = img.info.get("icc_profile")
        upright = upright_rgb(img)
        exif = exif_without_names(upright.getexif())
        out = io.BytesIO()
        upright.save(
            out,
            "JPEG",
            quality=settings.HEIC_QUALITY,
            exif=exif,
            icc_profile=icc,
        )
    return out.getvalue()
