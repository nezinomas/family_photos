"""Helpers the photo tests share: requests as a browser sends them, the photos a
page shows, and photo files to upload."""

import io
import re

from django.urls import reverse
from PIL import Image

from ..models import Photo, Tag

GPS = 0x8825
EXIF_IFD = 0x8769
DATE_TAKEN = 0x9003


def tiles(content: str) -> list[int]:
    """The numbers of the photos a page shows as tiles, in order."""
    return [
        int(n)
        for n in re.findall(r'class="tile__link" href="/nuotrauka/(\d+)/', content)
    ]


def page(client, number) -> str:
    return client.get(reverse("photos:photo", args=[number])).content.decode()


def edit(client, number, tags=(), **fields):
    """Post the edit form as a browser does: fields as typed, tags as (name,
    position note) rows, the photo's current tags counted as the initial rows."""
    opened = list(
        Tag.objects.filter(photo__number=number).values_list("person__name", flat=True)
    )
    data = {
        "tags-TOTAL_FORMS": len(tags),
        "tags-INITIAL_FORMS": len(opened),
        "tags_before": opened,
        **fields,
    }
    for i, (name, note) in enumerate(tags):
        data[f"tags-{i}-name"] = name
        data[f"tags-{i}-position_note"] = note
    return client.post(reverse("photos:photo_edit", args=[number]), data)


def tags_of(photo) -> list[tuple[str, str]]:
    return sorted(photo.tags.values_list("person__name", "position_note"))


def restore(client, revision):
    return client.post(
        reverse("photos:restore", args=[revision.photo.number, revision.pk])
    )


def merge(client, number, kept):
    return client.post(reverse("photos:photo_merge", args=[number]), {"kept": kept})


def jpeg(colour="red", size=(800, 600), gps=False, xmp=b"") -> bytes:
    exif = Image.Exif()
    exif[EXIF_IFD] = {DATE_TAKEN: "1975:06:01 12:00:00"}
    if gps:
        exif[GPS] = {1: "N", 2: (54.0, 41.0, 12.0), 3: "E", 4: (25.0, 17.0, 3.0)}
    out = io.BytesIO()
    Image.new("RGB", size, colour).save(out, "JPEG", exif=exif.tobytes(), xmp=xmp)
    return out.getvalue()


def stored(photo: Photo, side="front") -> bytes:
    with photo.original(side).open("rb") as f:
        return f.read()
