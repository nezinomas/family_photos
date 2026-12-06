from dataclasses import dataclass
from datetime import datetime

from django.db.models import QuerySet
from django.urls import reverse

from ...config.site import site_url
from ..models import Invite, User


@dataclass
class InviteRow:
    invite: Invite
    # "joined", "revoked", "expired" or "open"; the template words each
    state: str
    # the link to send, while the invite is open; "" after
    link: str


class InviteModelService:
    """The invites, for administrators only: nothing to scope by member."""

    @staticmethod
    def rows(now: datetime) -> list[InviteRow]:
        """Every invite, newest first, with its state and, while open, its link."""
        return [
            _invite_row(invite, now)
            for invite in Invite.objects.select_related("accepted_by")
        ]


class MemberModelService:
    """The members, for administrators only: nothing to scope by member."""

    @staticmethod
    def listed() -> QuerySet:
        """Active before deactivated, administrators first, then by username."""
        return User.objects.order_by("-is_active", "-is_staff", "username")

    @staticmethod
    def active() -> QuerySet:
        """The members promoted, demoted or deactivated on the Members page."""
        return User.objects.filter(is_active=True)

    @staticmethod
    def deactivated() -> QuerySet:
        """The members only reactivation applies to."""
        return User.objects.filter(is_active=False)

    @staticmethod
    def login_link_takers() -> QuerySet:
        """Active members who are not administrators: an administrator with a
        login link could log in as another and set their password."""
        return User.objects.filter(is_active=True, is_staff=False)


def _invite_row(invite: Invite, now: datetime) -> InviteRow:
    if invite.accepted_by_id:
        return InviteRow(invite, "joined", "")
    if invite.is_revoked:
        return InviteRow(invite, "revoked", "")
    if not invite.is_open(now):
        return InviteRow(invite, "expired", "")
    link = site_url(reverse("users:invite_signup", args=[invite.token]))
    return InviteRow(invite, "open", link)
