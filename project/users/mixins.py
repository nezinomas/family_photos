from django.contrib.auth.mixins import UserPassesTestMixin


class StaffOnlyMixin(UserPassesTestMixin):
    """The view answers 403 to anyone but an administrator."""

    def test_func(self) -> bool:
        return self.request.user.is_staff
