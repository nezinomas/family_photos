from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from ...services.archive_import import ArchiveError, ArchiveImport


class Command(BaseCommand):
    help = "Įkelia nuotraukas iš skenavimo archyvo aplanko (su manifest.csv)."

    def add_arguments(self, parser):
        parser.add_argument("folder", type=Path)

    def handle(self, *args, **options):
        try:
            report = ArchiveImport.run(options["folder"])
        except ArchiveError as e:
            raise CommandError(str(e)) from e

        for error in report.errors:
            self.stderr.write(error)
        self.stdout.write(report.summary())
