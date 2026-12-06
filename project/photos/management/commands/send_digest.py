from django.core.management.base import BaseCommand
from django.utils import timezone

from ...services.digest import Digest


class Command(BaseCommand):
    help = "Emails each opted-in member what is new since their last digest."

    def handle(self, *args, **options) -> None:
        sent = Digest.send_all(timezone.now())
        self.stdout.write(f"Digests sent: {sent}")
