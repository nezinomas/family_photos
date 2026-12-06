from dataclasses import dataclass

from django.utils import timezone

from ..models import User


@dataclass
class DigestChoice:
    """A member with an address says whether they want the news by email."""

    @classmethod
    def run(cls, user: User, wants: bool) -> None:
        fields = ["wants_digest"]
        if wants and not user.wants_digest:
            # the first letter carries what is new from here, not since signing up
            user.digest_sent_at = timezone.now()
            fields.append("digest_sent_at")
        user.wants_digest = wants
        # only what changed: a digest run may have just moved digest_sent_at
        user.save(update_fields=fields)
