from dataclasses import dataclass

from django.core.files.storage import default_storage
from PIL import Image

from ..models import Photo
from .duplicates import difference_hash
from .images import upright_rgb


@dataclass
class FrontHashes:
    """The fronts of photos imported before fronts were hashed, hashed now in a
    fixed number of queries; `missing` names each photo whose front file is gone
    or is no image."""

    hashed: int
    missing: list[str]

    @classmethod
    def run(cls) -> "FrontHashes":
        photos = Photo.objects.exclude(front="").filter(front_hash="")
        hashed, missing = [], []
        for photo in photos.only("pk", "number", "front"):
            name = photo.front.name
            if not default_storage.exists(name):
                missing.append(f"{photo.label}: no file {name}")
                continue
            try:
                with default_storage.open(name, "rb") as f, Image.open(f) as img:
                    photo.front_hash = difference_hash(upright_rgb(img))
            except OSError:
                # one broken file must not cost the hashes of the others
                missing.append(f"{photo.label}: not an image {name}")
                continue
            hashed.append(photo)
        Photo.objects.bulk_update(hashed, ["front_hash"])
        return cls(len(hashed), missing)
