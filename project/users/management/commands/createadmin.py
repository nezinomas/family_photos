from getpass import getpass

from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError

from ...models import User


class Command(BaseCommand):
    help = "Makes the first administrator; refuses once any user exists."

    def add_arguments(self, parser):
        parser.add_argument("username")

    def handle(self, *args, **options):
        if User.objects.exists():
            raise CommandError("A user already exists; this makes only the first.")

        user = User(username=options["username"], is_staff=True)
        password = getpass("Password: ")
        if password != getpass("Password again: "):
            raise CommandError("The passwords differ.")
        try:
            user.full_clean(exclude=["password"])
            validate_password(password, user)
        except ValidationError as e:
            raise CommandError(" ".join(e.messages)) from e

        user.set_password(password)
        user.save()
        self.stdout.write(f"Administrator {user.username} created.")
