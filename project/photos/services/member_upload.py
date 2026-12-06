from dataclasses import dataclass
from datetime import datetime

from django.db import transaction
from django.utils.translation import gettext as _

from ...users.models import User
from ..models import Photo
from .duplicates import closest
from .images import Derived
from .model_services import PhotoModelService
from .photo_upload import PhotoUpload


@dataclass
class MemberUpload:
    """The photos a member uploads at once, all or none, and a warning for each
    that looks like a photo the member may already see."""

    photos: list[Photo]
    warnings: list[str]

    @classmethod
    def run(
        cls,
        photos: list[dict[str, Derived]],
        phone: bool,
        user: User,
        now: datetime,
    ) -> "MemberUpload":
        # all or none: a failure on the third photo leaves no first two to upload again
        with transaction.atomic():
            made = [PhotoUpload.run(sides, phone, now) for sides in photos]
        return cls(made, _warnings(made, user))


def _warnings(photos: list[Photo], user: User) -> list[str]:
    # only a photo this member may see is named; one query for them all
    others = PhotoModelService(user).front_hashes()
    warnings = []
    for photo in photos:
        rest = [(number, hash_) for pk, number, hash_ in others if pk != photo.pk]
        if like := closest(photo.front_hash, rest):
            like = f"{like[0]:04d}"
            if len(photos) == 1:
                text = _("Looks like %(number)s") % {"number": like}
            else:
                text = _("%(new)s looks like %(number)s") % {
                    "new": photo.label,
                    "number": like,
                }
            warnings.append(text)
    return warnings
