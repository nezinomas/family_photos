"""A photo's side as the site keeps it: the original, a web copy and a thumbnail,
made from the image before anything is saved, then stored under the photo's
folder. The archive import and members' uploads both go through here."""

import io
from dataclasses import dataclass

from django.conf import settings
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from PIL import Image, ImageOps

from ..models import Photo
from .duplicates import difference_hash


@dataclass
class Derived:
    """An image's files, read and resized before anything is saved."""

    original: bytes
    suffix: str
    web: bytes
    thumb: bytes
    web_size: tuple[int, int]
    front_hash: str


def upright_rgb(img: Image.Image) -> Image.Image:
    """An image turned the way its EXIF says, in RGB: how every side is read."""
    return ImageOps.exif_transpose(img).convert("RGB")


def derive(data: bytes, suffix: str) -> Derived:
    """An image's web and thumb copies and front hash; OSError when it is no image."""
    with Image.open(io.BytesIO(data)) as img:
        img.load()
        upright = upright_rgb(img)

    web = upright.copy()
    web.thumbnail((settings.WEB_SIZE,) * 2, Image.Resampling.LANCZOS)
    thumb = upright.copy()
    thumb.thumbnail((settings.THUMB_SIZE,) * 2, Image.Resampling.LANCZOS)

    return Derived(
        original=data,
        suffix=suffix,
        web=_jpeg(web, settings.WEB_QUALITY),
        thumb=_jpeg(thumb, settings.THUMB_QUALITY),
        web_size=web.size,
        front_hash=difference_hash(upright),
    )


def _jpeg(img: Image.Image, quality: int) -> bytes:
    out = io.BytesIO()
    img.save(out, "JPEG", quality=quality, optimize=True, progressive=True)
    return out.getvalue()


def attach(photo: Photo, side: str, derived: Derived) -> None:
    """Save a side's files under their plain names, replacing what is there,
    so a re-import keeps the names the photo already points to."""
    folder = photo.folder
    files = {
        side: (f"{side}{derived.suffix}", derived.original),
        f"{side}_web": (f"{side}_web.jpg", derived.web),
        f"{side}_thumb": (f"{side}_thumb.jpg", derived.thumb),
    }
    for attr, (name, data) in files.items():
        default_storage.delete(f"{folder}/{name}")
        saved = default_storage.save(f"{folder}/{name}", ContentFile(data))
        setattr(photo, attr, saved)
    if side == "front":
        photo.front_hash = derived.front_hash
