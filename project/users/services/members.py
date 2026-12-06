"""What an administrator does to a member on the Members page, one service each."""

from dataclasses import dataclass
from datetime import datetime

from django.db import transaction
from django.utils.translation import gettext_lazy as _

from ..models import Invite, User
from .login_links import drop_login_links


class MemberChangeRefusedError(Exception):
    pass


@dataclass
class MemberPromotion:
    """A member made an administrator."""

    @classmethod
    def run(cls, member: User) -> None:
        with transaction.atomic():
            member.is_staff = True
            member.save(update_fields=["is_staff"])
            # a link made while they were a member must not log anyone in as an
            # administrator (none is made for one)
            drop_login_links(member)


@dataclass
class MemberDemotion:
    """An administrator made a plain member again."""

    @classmethod
    def run(cls, actor: User, member: User) -> None:
        with transaction.atomic():
            _refuse_removing(actor, member)
            member.is_staff = False
            member.save(update_fields=["is_staff"])


@dataclass
class MemberDeactivation:
    """A member shut out: no session, no password, no link of theirs works."""

    @classmethod
    def run(cls, actor: User, member: User, now: datetime) -> None:
        with transaction.atomic():
            _refuse_removing(actor, member)
            member.is_active = member.is_staff = False
            member.person = None
            # ends every session and the old password: a reactivated member comes
            # back only through a login link
            member.set_unusable_password()
            member.save(update_fields=["is_active", "is_staff", "person", "password"])
            # a deactivated account's links must not let anyone else in
            Invite.objects.filter(
                created_by=member, accepted_by=None, revoked_at=None
            ).update(revoked_at=now)
            drop_login_links(member)


@dataclass
class MemberReactivation:
    """A deactivated member let back in, as a plain member."""

    @classmethod
    def run(cls, member: User) -> None:
        member.is_active = True
        member.save(update_fields=["is_active"])


def _refuse_removing(actor: User, member: User) -> None:
    """Refuse a change that leaves no active administrator, or that an
    administrator makes to their own account."""
    # locks the active administrators: two cannot remove each other at once
    admins = list(
        User.objects.select_for_update()
        .filter(is_staff=True, is_active=True)
        .values_list("pk", flat=True)
    )
    if admins == [member.pk]:
        raise MemberChangeRefusedError(_("The last administrator cannot be removed."))
    if member.pk == actor.pk:
        raise MemberChangeRefusedError(_("You cannot change your own account."))
