"""Near-identical photos: a difference hash per front (photo_merge.py merges one).

The hash (dHash) shrinks the front to 9×8 grey pixels and keeps, for each pair of
neighbours in a row, whether the left one is brighter: 64 bits that survive
resizing, recompression and small touch-ups. Two fronts whose hashes differ in at
most DUPLICATE_THRESHOLD bits (a setting) are flagged; nothing is hidden on a
flag alone.
"""

import itertools
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass

from django.conf import settings
from PIL import Image

from ..models import Photo

# the grey grid a front shrinks to: one more column than compared pairs in a row
COLUMNS, ROWS = 9, 8


def difference_hash(img: Image.Image) -> str:
    grey = img.convert("L").resize((COLUMNS, ROWS), Image.Resampling.LANCZOS)
    pixels = grey.tobytes()
    bits = 0
    for row in range(ROWS):
        for col in range(COLUMNS - 1):
            left = pixels[row * COLUMNS + col]
            bits = bits << 1 | (left > pixels[row * COLUMNS + col + 1])
    return f"{bits:016x}"


HASH_BITS = 64


class FrontIndex:
    """Fronts by number, to find those within DUPLICATE_THRESHOLD bits of one
    without comparing it with every other: two hashes that differ in at most t
    bits agree exactly on at least one of t + 1 slices of them (pigeonhole), so
    only the fronts sharing a slice are compared."""

    def __init__(self, fronts: Iterable[tuple[int, str]] = ()) -> None:
        self.most = settings.DUPLICATE_THRESHOLD
        self.slices = [(0, 0)]
        if self.most < HASH_BITS:
            count = self.most + 1
            bounds = [HASH_BITS * i // count for i in range(count + 1)]
            self.slices = list(itertools.pairwise(bounds))
        # else every front is near: one empty slice puts them all in one bucket
        self.hashes: dict[int, int] = {}
        self.buckets: dict[tuple[int, int], set[int]] = defaultdict(set)
        for number, front_hash in fronts:
            self.add(number, front_hash)

    def add(self, number: int, front_hash: str) -> None:
        """Index a front, in place of any this number had; no hash, no front."""
        self.remove(number)
        if not front_hash:
            return
        value = int(front_hash, 16)
        self.hashes[number] = value
        for key in self._keys(value):
            self.buckets[key].add(number)

    def remove(self, number: int) -> None:
        value = self.hashes.pop(number, None)
        if value is None:
            return
        for key in self._keys(value):
            self.buckets[key].discard(number)

    def like(self, front_hash: str, number: int) -> list[int]:
        """Numbers of the fronts that look like this one, closest first; never
        this photo's own number."""
        if not front_hash:
            return []
        value = int(front_hash, 16)
        candidates = set().union(
            *(self.buckets.get(key, ()) for key in self._keys(value))
        )
        candidates.discard(number)
        near = [
            (gap, other)
            for other in candidates
            if (gap := (value ^ self.hashes[other]).bit_count()) <= self.most
        ]
        return [other for _, other in sorted(near)]

    def _keys(self, value: int) -> list[tuple[int, int]]:
        """Each slice of the hash, keyed by where it starts."""
        return [
            (start, value >> start & (1 << end - start) - 1)
            for start, end in self.slices
        ]


def closest(
    number: int, front_hash: str, others: Iterable[tuple[int, str]]
) -> list[int]:
    """Numbers of the other photos whose front looks like photo number's, closest
    first."""
    return FrontIndex(others).like(front_hash, number)


@dataclass
class Lookalikes:
    """Numbers of the photos not hidden that look like this one, closest first,
    in one query."""

    @classmethod
    def run(cls, photo: Photo) -> list[int]:
        others = (
            Photo.objects.not_hidden()
            .exclude(pk=photo.pk)
            .exclude(front_hash="")
            .values_list("number", "front_hash")
        )
        return closest(photo.number, photo.front_hash, others)
