"""Near-identical photos: a difference hash per front (photo_merge.py merges one).

The hash (dHash) shrinks the front to 9×8 grey pixels and keeps, for each pair of
neighbours in a row, whether the left one is brighter: 64 bits that survive
resizing, recompression and small touch-ups. Two fronts whose hashes differ in at
most DUPLICATE_THRESHOLD bits (a setting) are flagged; nothing is hidden on a
flag alone.
"""

from collections.abc import Iterable

from django.conf import settings
from PIL import Image

from ..models import Photo


def difference_hash(img: Image.Image) -> str:
    grey = img.convert("L").resize((9, 8), Image.Resampling.LANCZOS)
    pixels = grey.tobytes()
    bits = 0
    for row in range(8):
        for col in range(8):
            left = pixels[row * 9 + col]
            bits = bits << 1 | (left > pixels[row * 9 + col + 1])
    return f"{bits:016x}"


def distance(a: str, b: str) -> int:
    return (int(a, 16) ^ int(b, 16)).bit_count()


def closest(front_hash: str, others: Iterable[tuple[int, str]]) -> list[int]:
    """Numbers of the photos whose front looks like this one, closest first."""
    if not front_hash:
        return []
    most = settings.DUPLICATE_THRESHOLD
    near = [
        (gap, number)
        for number, other in others
        if other and (gap := distance(front_hash, other)) <= most
    ]
    return [number for _, number in sorted(near)]


def lookalikes(photo: Photo) -> list[int]:
    """Shown photos that look like this one, in one query."""
    others = (
        Photo.objects.not_hidden()
        .exclude(pk=photo.pk)
        .exclude(front_hash="")
        .values_list("number", "front_hash")
    )
    return closest(photo.front_hash, others) if photo.front_hash else []
