from pathlib import Path

from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.utils import timezone

from ...services.archive_import import ArchiveImport
from ...services.manifest import ArchiveError


class Command(BaseCommand):
    help = "Imports photos from a scanner archive folder (with manifest.csv)."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("folder", type=Path)

    def handle(self, *args, **options) -> None:
        try:
            report = ArchiveImport.run(options["folder"], timezone.now())
        except ArchiveError as e:
            raise CommandError(str(e)) from e

        for error in report.errors:
            self.stderr.write(error)
        self.stdout.write(report.summary())
        for notice in report.notices():
            self.stdout.write(notice)
