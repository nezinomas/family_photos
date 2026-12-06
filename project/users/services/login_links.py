from dataclasses import dataclass

from django.db import transaction
from django.utils import timezone

from ..models import LoginLink, User, token_hash


class LinkExpiredError(Exception):
    """No link has this token, or it is used, too old, or its member gone."""


@dataclass
class LoginLinkCheck:
    """The member a login link logs in, while it still works."""

    @classmethod
    def run(cls, token: str) -> User:
        return _working(token).user


@dataclass
class LoginLinkSpend:
    """A login link used up, once: a second use at the same moment finds it
    spent."""

    @classmethod
    def run(cls, token: str) -> User:
        with transaction.atomic():
            link = _working(token, lock=True)
            link.used_at = timezone.now()
            link.save(update_fields=["used_at"])
        return link.user


def _working(token: str, lock: bool = False) -> LoginLink:
    links = LoginLink.objects.select_related("user")
    if lock:
        links = links.select_for_update()
    link = links.filter(token_hash=token_hash(token)).first()
    if link is None or not link.works(timezone.now()):
        raise LinkExpiredError
    return link
