from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.urls import reverse

from ...models import User
from ...services.login_links import LoginLinkIssue


class Command(BaseCommand):
    help = (
        "Makes the first administrator and prints a login link to set the password; "
        "run again for them until they set one. Refuses once anyone else exists."
    )

    def add_arguments(self, parser):
        parser.add_argument("username")

    def handle(self, *args, **options):
        user = self._first_administrator(options["username"])
        path = reverse("users:login_link", args=[LoginLinkIssue.run(user)])
        self.stdout.write(f"Administrator {user.username}: log in once with")
        self.stdout.write(settings.SITE_URL.rstrip("/") + path)

    def _first_administrator(self, username):
        users = list(User.objects.all()[:2])
        if not users:
            user = User(username=username, is_staff=True)
            user.set_unusable_password()
            try:
                user.full_clean(exclude=["password"])
            except ValidationError as e:
                raise CommandError(" ".join(e.messages)) from e
            user.save()
            return user

        # the printed link was lost or expired before the password was set
        user = users[0]
        if len(users) == 1 and user.username == username:
            if not user.has_usable_password():
                return user
        raise CommandError("A user already exists; this makes only the first.")
