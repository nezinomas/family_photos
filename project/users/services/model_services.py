from django.db.models import QuerySet

from ..models import Invite, User


class InviteModelService:
    """The invites, for administrators only: nothing to scope by member."""

    @staticmethod
    def with_members() -> QuerySet:
        """Every invite, with the member who signed up through it."""
        return Invite.objects.select_related("accepted_by")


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
