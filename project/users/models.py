import hashlib
import secrets
from datetime import datetime, timedelta

from django.conf import settings
from django.contrib.auth.models import AbstractUser
from django.contrib.auth.signals import user_logged_in
from django.db import models
from django.dispatch import receiver
from django.utils import timezone
from django.utils.translation import gettext_lazy as _


class User(AbstractUser):
    # NULL when a member gave none: many may have none, but an address is one person's
    email = models.EmailField(_("Email (optional)"), null=True, blank=True, unique=True)
    # NULL until the member says "This is me" on a person's page: most never will
    person = models.OneToOneField(
        "photos.Person",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="member",
    )
    wants_digest = models.BooleanField(_("Send me the letter"), default=False)
    # the digest lists what was shown after this; opting in moves it to that moment
    digest_sent_at = models.DateTimeField(default=timezone.now)

    def clean(self):
        super().clean()
        # AbstractUser.clean turns a missing email into "", which the unique column
        # would allow only once
        self.email = self.email or None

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


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class LoginLink(models.Model):
    # only the hash is kept: a database copy must not let anyone log in
    token_hash = models.CharField(max_length=64, unique=True)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="login_links"
    )
    created_at = models.DateTimeField(default=timezone.now)
    # NULL until the link logs its user in: an unused link is a real state
    used_at = models.DateTimeField(null=True, blank=True)

    @classmethod
    def issue(cls, user: User) -> str:
        token = new_token()
        drop_login_links(user)
        cls.objects.create(token_hash=token_hash(token), user=user)
        return token

    def works(self, now: datetime) -> bool:
        return (
            self.used_at is None
            and self.user.is_active
            and now < self.created_at + timedelta(days=settings.LOGIN_LINK_VALID_DAYS)
        )


def drop_login_links(user: User) -> None:
    # a member has one way in by link at a time, and none once they are in
    LoginLink.objects.filter(user=user, used_at=None).delete()


@receiver(user_logged_in, dispatch_uid="drop_login_links")
def drop_login_links_on_login(sender, user, **kwargs):
    drop_login_links(user)
