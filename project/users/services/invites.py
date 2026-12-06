from dataclasses import dataclass

from django.db import transaction
from django.utils import timezone

from ..forms import SignupForm
from ..models import Invite, User


class InviteClosedError(Exception):
    """The invite was revoked or used, or grew too old; `invite` is as it is now."""

    def __init__(self, invite: Invite):
        super().__init__()
        self.invite = invite


@dataclass
class InviteAcceptance:
    """A signup through an open invite: the new member, and the invite marked
    used by them."""

    @classmethod
    def run(cls, invite: Invite, form: SignupForm) -> User:
        with transaction.atomic():
            # a revoke or a second signup on the same token may have landed meanwhile
            invite = Invite.objects.select_for_update().get(pk=invite.pk)
            if not invite.is_open(timezone.now()):
                raise InviteClosedError(invite)
            user = form.save()
            invite.accepted_by = user
            invite.save(update_fields=["accepted_by"])
        return user


@dataclass
class InviteRevocation:
    """An open invite closed by an administrator; a used one stays as it is."""

    @classmethod
    def run(cls, invite: Invite) -> None:
        with transaction.atomic():
            invite = Invite.objects.select_for_update().get(pk=invite.pk)
            if invite.is_open(timezone.now()):
                invite.revoked_at = timezone.now()
                invite.save(update_fields=["revoked_at"])
