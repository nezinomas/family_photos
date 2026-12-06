from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from ...services.digest import Digest


class Command(BaseCommand):
    help = "Emails each opted-in member what is new since their last digest."

    def handle(self, *args, **options) -> None:
        run = Digest.send_all(timezone.now())
        self.stdout.write(f"Digests sent: {run.sent}")
        if run.failed:
            # an error and a non-zero exit, so cron mails it: a refused app
            # password must not pass as "Digests sent: 0"
            raise CommandError(
                f"Digests not sent: {len(run.failed)} ({', '.join(run.failed)}); "
                "see the site log"
            )
