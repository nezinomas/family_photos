from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.urls import reverse

from ...services.first_administrator import (
    AdministratorRefusedError,
    FirstAdministrator,
)
from ...services.login_links import LoginLinkIssue


class Command(BaseCommand):
    help = (
        "Makes the first administrator and prints a login link to set the password; "
        "run again for them until they set one. Refuses once anyone else exists."
    )

    def add_arguments(self, parser):
        parser.add_argument("username")

    def handle(self, *args, **options):
        try:
            user = FirstAdministrator.run(options["username"])
        except AdministratorRefusedError as e:
            raise CommandError(str(e)) from e
        path = reverse("users:login_link", args=[LoginLinkIssue.run(user)])
        self.stdout.write(f"Administrator {user.username}: log in once with")
        self.stdout.write(settings.SITE_URL.rstrip("/") + path)
