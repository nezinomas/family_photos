from dataclasses import dataclass

from django.core.exceptions import ValidationError

from ..models import User


class AdministratorRefusedError(Exception):
    """Someone else exists already, or the username is not a valid one."""


@dataclass
class FirstAdministrator:
    """The site's first administrator, made without a password; asked again for
    them while they have not set one (the printed login link was lost or
    expired). Refused once anyone else exists."""

    @classmethod
    def run(cls, username: str) -> User:
        users = list(User.objects.all()[:2])
        if not users:
            return cls._make(username)
        user = users[0]
        if len(users) == 1 and user.username == username:
            if not user.has_usable_password():
                return user
        raise AdministratorRefusedError(
            "A user already exists; this makes only the first."
        )

    @staticmethod
    def _make(username: str) -> User:
        user = User(username=username, is_staff=True)
        user.set_unusable_password()
        try:
            user.full_clean(exclude=["password"])
        except ValidationError as e:
            raise AdministratorRefusedError(" ".join(e.messages)) from e
        user.save()
        return user
