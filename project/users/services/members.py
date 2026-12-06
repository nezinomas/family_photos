from dataclasses import dataclass

from django.db import transaction
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from ..models import Invite, User
from .login_links import drop_login_links


class MemberChangeRefusedError(Exception):
    pass


# what each action on the Members page sets on the member
CHANGES = {
    "promote": {"is_staff": True},
    "demote": {"is_staff": False},
    "deactivate": {"is_active": False, "is_staff": False, "person": None},
    "reactivate": {"is_active": True},
}

# the actions that can leave the site without an active administrator
REMOVING = {"demote", "deactivate"}


@dataclass
class MemberChange:
    actor: User
    member: User
    action: str

    @classmethod
    def apply(cls, actor: User, member: User, action: str) -> None:
        cls(actor, member, action)._apply()

    def _apply(self) -> None:
        with transaction.atomic():
            if self.action in REMOVING:
                self._refuse_removing()
            for field, value in CHANGES[self.action].items():
                setattr(self.member, field, value)
            self.member.save(update_fields=list(CHANGES[self.action]))
            if self.action == "promote":
                # a link made while they were a member must not log anyone in as
                # an administrator (none is made for one)
                drop_login_links(self.member)
            if self.action == "deactivate":
                # a deactivated account's links must not let anyone else in
                Invite.objects.filter(
                    created_by=self.member, accepted_by=None, revoked_at=None
                ).update(revoked_at=timezone.now())
                drop_login_links(self.member)
                # ends every session and the old password: a reactivated member
                # comes back only through a login link
                self.member.set_unusable_password()
                self.member.save(update_fields=["password"])

    def _refuse_removing(self) -> None:
        # locks the active administrators: two cannot remove each other at once
        admins = list(
            User.objects.select_for_update()
            .filter(is_staff=True, is_active=True)
            .values_list("pk", flat=True)
        )
        if admins == [self.member.pk]:
            raise MemberChangeRefusedError(
                _("The last administrator cannot be removed.")
            )
        if self.member.pk == self.actor.pk:
            raise MemberChangeRefusedError(_("You cannot change your own account."))
