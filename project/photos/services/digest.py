"""The digest: one letter per opted-in member with what was shown and said since
their last one."""

import logging
import smtplib
from dataclasses import dataclass
from datetime import datetime, timedelta

from django.conf import settings
from django.core.mail import EmailMessage
from django.template.loader import render_to_string
from django.utils import translation
from django.utils.translation import gettext

from ...config.site import site_url
from ...users.models import User
from ..models import Comment, Photo

logger = logging.getLogger(__name__)


@dataclass
class Run:
    """What one digest run did: letters sent, and the usernames whose letter the
    mail server refused."""

    sent: int
    failed: list[str]


@dataclass
class Digest:
    member: User
    photos: list[Photo]
    comments: list[Comment]

    @classmethod
    def send_all(cls, now: datetime) -> "Run":
        """Sends each member's letter, skipping those with nothing new; returns how
        many went and whose did not. A letter that fails is logged and tried again
        next run."""
        # a publish or comment stamped just before the run may commit just after its
        # queries: the run looks only this far back from its start, the rest waits
        until = now - timedelta(minutes=settings.DIGEST_SETTLE_MINUTES)
        members = list(
            User.objects.filter(wants_digest=True, is_active=True, email__isnull=False)
            .exclude(email="")
            .order_by("pk")
        )
        if not members:
            return Run(sent=0, failed=[])

        since = min(member.digest_sent_at for member in members)
        photos = list(
            Photo.objects.shown()
            .filter(shown_at__gt=since, shown_at__lte=until)
            .select_related("place")
            .order_by("shown_at", "number")
        )
        comments = list(
            Comment.objects.filter(
                photo__in=Photo.objects.shown(),
                created_at__gt=since,
                created_at__lte=until,
            ).select_related("photo", "author")
        )

        sent, failed = 0, []
        with translation.override(settings.LANGUAGE_CODE):
            for member in members:
                digest = cls._for(member, photos, comments)
                if not (digest.photos or digest.comments):
                    continue
                try:
                    digest._letter().send()
                except (smtplib.SMTPException, OSError):
                    # one refused address must not stop the letters after it
                    logger.exception("digest to %s not sent", member.username)
                    failed.append(member.username)
                    continue
                # saved at once: a run killed later does not send this one again
                User.objects.filter(pk=member.pk).update(digest_sent_at=until)
                sent += 1
        return Run(sent=sent, failed=failed)

    @classmethod
    def _for(
        cls, member: User, photos: list[Photo], comments: list[Comment]
    ) -> "Digest":
        since = member.digest_sent_at
        return cls(
            member=member,
            photos=[photo for photo in photos if photo.shown_at > since],
            comments=[
                comment
                for comment in comments
                if comment.created_at > since and comment.author_id != member.pk
            ],
        )

    def _letter(self) -> EmailMessage:
        body = render_to_string(
            "email/digest.txt",
            {
                "member": self.member,
                "photos": self.photos,
                "comments": self.comments,
                "site_url": site_url(),
            },
        )
        subject = gettext("New in the family album")
        return EmailMessage(subject, body, to=[self.member.email])
