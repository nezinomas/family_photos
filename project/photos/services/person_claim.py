from dataclasses import dataclass

from django.db import IntegrityError, transaction

from ...users.models import User
from ..models import Person


class ClaimRefusedError(Exception):
    """The member is another person already, or another member is this one."""


@dataclass
class PersonClaim:
    """ "This is me": a member links themselves to a person, or undoes it. One
    person a member, and one member a person."""

    user: User
    person: Person

    @classmethod
    def run(cls, user: User, person: Person, undo: bool) -> None:
        claim = cls(user, person)
        if undo:
            claim._undo()
        else:
            claim._claim()

    def _undo(self) -> None:
        if self.user.person_id == self.person.pk:
            self.user.person = None
            self.user.save(update_fields=["person"])

    def _claim(self) -> None:
        if self.user.person_id == self.person.pk:
            return
        if self.user.person_id or User.objects.filter(person=self.person).exists():
            raise ClaimRefusedError
        self.user.person = self.person
        try:
            with transaction.atomic():
                self.user.save(update_fields=["person"])
        except IntegrityError:
            # another member claimed them a moment ago
            raise ClaimRefusedError from None
