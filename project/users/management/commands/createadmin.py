from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.urls import reverse

from ....config.site import site_url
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

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("username")

    def handle(self, *args, **options) -> None:
        try:
            user = FirstAdministrator.run(options["username"])
        except AdministratorRefusedError as e:
            raise CommandError(str(e)) from e
        path = reverse("users:login_link", args=[LoginLinkIssue.run(user)])
        self.stdout.write(f"Administrator {user.username}: log in once with")
        self.stdout.write(site_url(path))
