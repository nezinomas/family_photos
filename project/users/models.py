import secrets
from datetime import datetime, timedelta

from django.conf import settings
from django.contrib.auth.models import AbstractUser
from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _


class User(AbstractUser):
    def display_name(self) -> str:
        return self.get_full_name() or self.username


def new_token() -> str:
    return secrets.token_urlsafe(32)


class Invite(models.Model):
    token = models.CharField(max_length=64, unique=True, default=new_token)
    name = models.CharField(_("For"), max_length=150)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="invites_made"
    )
    created_at = models.DateTimeField(default=timezone.now)
    # NULL until someone signs up with it: an open invite is a real state
    accepted_by = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="invite",
    )

    # NULL while not revoked: most invites never are
    revoked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.name

    def expires_at(self) -> datetime:
        return self.created_at + timedelta(days=settings.INVITE_VALID_DAYS)

    def is_open(self, now: datetime) -> bool:
        return (
            self.accepted_by_id is None
            and self.revoked_at is None
            and now < self.expires_at()
        )
