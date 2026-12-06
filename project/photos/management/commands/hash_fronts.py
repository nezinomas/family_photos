from django.core.files.storage import default_storage
from django.core.management.base import BaseCommand
from PIL import Image, ImageOps

from ...models import Photo
from ...services.duplicates import difference_hash


class Command(BaseCommand):
    help = "Hashes the fronts of photos imported before fronts were hashed."

    def handle(self, *args, **options):
        photos = Photo.objects.exclude(front="").filter(front_hash="")
        done = 0
        for photo in photos.only("pk", "number", "front").iterator():
            if not default_storage.exists(photo.front.name):
                self.stderr.write(f"{photo.label}: no file {photo.front.name}")
                continue
            with (
                default_storage.open(photo.front.name, "rb") as f,
                Image.open(f) as img,
            ):
                front_hash = difference_hash(
                    # as the import reads a front
                    ImageOps.exif_transpose(img).convert("RGB")
                )
            Photo.objects.filter(pk=photo.pk).update(front_hash=front_hash)
            done += 1
        self.stdout.write(f"Hashed: {done}")
