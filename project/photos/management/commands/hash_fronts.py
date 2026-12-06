from django.core.management.base import BaseCommand

from ...services.front_hashes import FrontHashes


class Command(BaseCommand):
    help = "Hashes the fronts of photos imported before fronts were hashed."

    def handle(self, *args, **options) -> None:
        result = FrontHashes.run()
        for line in result.missing:
            self.stderr.write(line)
        self.stdout.write(f"Hashed: {result.hashed}")
