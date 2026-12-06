import re
import unicodedata

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.db.models.fields.files import FieldFile
from django.utils import timezone
from django.utils.translation import gettext
from django.utils.translation import gettext_lazy as _

from ..users.models import User
from .numbers import label


def tidy_name(text: str) -> str:
    """A name as typed, its spaces collapsed and its letters composed, so a
    pasted "O" + accent is the same name as a typed "Ó"."""
    return unicodedata.normalize("NFC", re.sub(r"\s+", " ", text).strip())


def decade_of(year: int) -> int:
    """The first year of a year's decade: 1965 → 1960."""
    return year // 10 * 10


class NameQuerySet(models.QuerySet):
    def named(self, names: list[str]) -> list:
        """Rows for these names, in their order, made when missing; a name matches
        in any case. A fixed number of queries however many names come."""
        if not names:
            return []
        rows = self._found(names)
        missing = {}
        for name in names:
            if _key(name) not in rows:
                # the first spelling is the one saved
                missing.setdefault(_key(name), name)
        if missing:
            # a name another member saves at the same moment is skipped here and
            # read back below
            self.bulk_create(
                [self.model(name=name) for name in missing.values()],
                ignore_conflicts=True,
            )
            rows |= self._found(list(missing.values()))
        return [rows.get(_key(name)) or self.get(_same(name)) for name in names]

    def one(self, name: str) -> models.Model:
        """The row for this name, made when missing."""
        if not name:
            raise ValueError("a name is needed")
        return self.named([name])[0]

    def _found(self, names: list[str]) -> dict:
        same = Q()
        for name in names:
            same |= _same(name)
        return {_key(row.name): row for row in self.filter(same)}


def _same(name: str) -> Q:
    # `=` follows the column's collation, as the unique index does; iexact covers
    # sqlite, whose `=` is case-sensitive
    return Q(name=name) | Q(name__iexact=name)


def _key(name: str) -> str:
    """A name as the column compares it: in any case. A name the collation counts
    as the same but this does not is read alone (named's last line)."""
    return name.casefold()


# Unique under utf8mb4_uca1400_lithuanian_as_ci: "ona" and "Ona" are one name,
# "Vytas" and "Vitas" two (MariaDB cannot build a Lower(name) constraint).
class Person(models.Model):
    name = models.CharField(_("Name"), max_length=120, unique=True)

    objects = NameQuerySet.as_manager()

    class Meta:
        ordering = ["name"]
        verbose_name = _("Person")
        verbose_name_plural = _("Persons")

    def __str__(self) -> str:
        return self.name


class Place(models.Model):
    name = models.CharField(_("Place"), max_length=160, unique=True)

    objects = NameQuerySet.as_manager()

    class Meta:
        ordering = ["name"]
        verbose_name = _("Place")
        verbose_name_plural = _("Places")

    def __str__(self) -> str:
        return self.name


class Collection(models.Model):
    """A named set of photos any member gives ("classmates"); not a person."""

    name = models.CharField(_("Collection"), max_length=120, unique=True)

    objects = NameQuerySet.as_manager()

    class Meta:
        ordering = ["name"]
        verbose_name = _("Collection")
        verbose_name_plural = _("Collections")

    def __str__(self) -> str:
        return self.name


# Members' uploads share one batch of this number (Before Wave 1 9); a scanner
# batch never reaches it.
UPLOADS_BATCH = 9000
# ...and numbered from here; an import never replaces one.
FIRST_UPLOAD_NUMBER = 9001
# the first photograph; no year before it is a photo's
FIRST_PHOTO_YEAR = 1839


class Batch(models.Model):
    number = models.PositiveIntegerField(unique=True)
    with_backs = models.BooleanField()
    scanned_at = models.DateTimeField()
    imported_at = models.DateTimeField(default=timezone.now)
    front_preview = models.ImageField(blank=True)
    back_preview = models.ImageField(blank=True)

    class Meta:
        ordering = ["-number"]
        verbose_name = _("Scan batch")
        verbose_name_plural = _("Scan batches")

    def __str__(self) -> str:
        if self.is_uploads:
            return gettext("Members' uploads")
        return self.label

    @property
    def label(self) -> str:
        return label(self.number)

    @property
    def is_uploads(self) -> bool:
        return self.number == UPLOADS_BATCH


def year_label(year: int | None, precision: str) -> str:
    """A year as members read it; in Lithuanian the archive import reads it back."""
    if year is None:
        return gettext("Undated")
    if precision == Photo.YearPrecision.ABOUT:
        return gettext("about %(year)s") % {"year": year}
    if precision == Photo.YearPrecision.DECADE:
        return gettext("%(decade)ss") % {"decade": decade_of(year)}
    return str(year)


class PhotoQuerySet(models.QuerySet):
    def not_hidden(self) -> "PhotoQuerySet":
        """Photos no administrator has withdrawn, published or not."""
        return self.filter(hidden_at__isnull=True)

    def shown(self) -> "PhotoQuerySet":
        """Photos members see: published and not hidden."""
        return self.not_hidden().filter(published=True)

    def kept_for(self, merged: "Photo") -> "PhotoQuerySet":
        """The photos `merged` may be merged into: another one not hidden, and for
        a published photo a published one, so members' tags and comments stay in
        their sight."""
        others = self.shown() if merged.published else self.not_hidden()
        return others.exclude(pk=merged.pk)

    def visible_to(self, user: User) -> "PhotoQuerySet":
        if user.is_staff:
            return self
        return self.shown()


class Photo(models.Model):
    class YearPrecision(models.TextChoices):
        EXACT = "exact", _("Exact year")
        ABOUT = "about", _("About that year")
        DECADE = "decade", _("That decade")

    class Status(models.TextChoices):
        OK = "ok", _("OK")
        FRONT_ONLY = "front only", _("Front only")
        BACK_MISSING = "back missing", _("Back missing")
        BACK_WITHOUT_FRONT = "back without front", _("Back without front")

    class Source(models.TextChoices):
        SCAN = "scan", _("Scanned")
        UPLOAD = "upload", _("Uploaded by a member")
        PHONE = "phone", _("Taken with a phone")

    number = models.PositiveIntegerField(unique=True)
    batch = models.ForeignKey(Batch, on_delete=models.PROTECT, related_name="photos")
    status = models.CharField(max_length=20, choices=Status.choices)
    source = models.CharField(
        max_length=10, choices=Source.choices, default=Source.SCAN
    )
    front = models.ImageField(blank=True)
    front_web = models.ImageField(blank=True)
    front_thumb = models.ImageField(blank=True)
    back = models.ImageField(blank=True)
    back_web = models.ImageField(blank=True)
    back_thumb = models.ImageField(blank=True)
    # a difference hash of the front, 16 hex digits; empty when there is no front
    front_hash = models.CharField(max_length=16, blank=True, default="")
    web_width = models.PositiveIntegerField(default=0)
    web_height = models.PositiveIntegerField(default=0)
    width_cm = models.FloatField(default=0.0)
    height_cm = models.FloatField(default=0.0)
    # NULL is an undated photo, a real state the gallery filters on
    year = models.PositiveSmallIntegerField(_("Year"), null=True, blank=True)
    year_precision = models.CharField(
        _("How sure"),
        max_length=10,
        choices=YearPrecision.choices,
        default=YearPrecision.EXACT,
    )
    # NULL is an unknown place
    place = models.ForeignKey(
        Place,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="photos",
    )
    people = models.ManyToManyField(
        Person, through="Tag", blank=True, related_name="photos"
    )
    collections = models.ManyToManyField(Collection, blank=True, related_name="photos")
    description = models.TextField(_("Description"), max_length=4000, blank=True)
    notes = models.TextField(_("Notes from scanning"), blank=True)
    published = models.BooleanField(_("Shown"), default=False)
    # NULL is a photo no administrator has withdrawn; publishing never sets it
    hidden_at = models.DateTimeField(null=True, blank=True)
    # NULL is a photo members have never seen
    shown_at = models.DateTimeField(null=True, blank=True)

    # a print's two sides, front first; each has its original, web copy and thumb
    SIDES = ("front", "back")
    # what a member edits on the photo page, a revision keeps and a merge fills
    DETAIL_FIELDS = ("year", "year_precision", "description", "place")

    objects = PhotoQuerySet.as_manager()

    class Meta:
        ordering = ["number"]
        verbose_name = _("Photo")
        verbose_name_plural = _("Photos")

    def __str__(self) -> str:
        return self.label

    @property
    def label(self) -> str:
        return label(self.number)

    @property
    def folder(self) -> str:
        """Where its files are stored."""
        return f"photos/{self.label}"

    def original(self, side: str) -> FieldFile:
        """The stored original of one side."""
        match side:
            case "front":
                return self.front
            case "back":
                return self.back
        raise ValueError(side)

    def set_side(self, side: str, original: str, web: str, thumb: str) -> None:
        """Point one side at its stored files."""
        match side:
            case "front":
                self.front, self.front_web, self.front_thumb = original, web, thumb
            case "back":
                self.back, self.back_web, self.back_thumb = original, web, thumb
            case _:
                raise ValueError(side)

    @staticmethod
    def side_fields(side: str) -> list[str]:
        """The columns set_side writes, for save(update_fields=…)."""
        match side:
            case "front":
                return ["front", "front_web", "front_thumb"]
            case "back":
                return ["back", "back_web", "back_thumb"]
        raise ValueError(side)

    @property
    def cover_thumb(self) -> FieldFile:
        return self.front_thumb or self.back_thumb

    @property
    def cover_web(self) -> FieldFile:
        return self.front_web or self.back_web

    @property
    def flips(self) -> bool:
        return bool(self.front_web and self.back_web)

    @property
    def is_phone(self) -> bool:
        return self.source == self.Source.PHONE

    @property
    def orientation(self) -> str:
        """landscape, portrait, or "" for a square photo, by its copy's size."""
        if self.web_width > self.web_height:
            return "landscape"
        if self.web_width < self.web_height:
            return "portrait"
        return ""

    @property
    def review_state(self) -> str:
        """Where the photo stands for members: hidden, shown or still waiting."""
        if self.hidden_at:
            return "hidden"
        return "shown" if self.published else "waiting"

    @property
    def has_writing(self) -> bool:
        # every back gets a thumb at import, so the gallery need not load `back`
        return bool(self.back_thumb)

    @property
    def decade_label(self) -> str:
        if self.year is None:
            return gettext("Undated")
        return str(decade_of(self.year))

    @property
    def year_label(self) -> str:
        return year_label(self.year, self.year_precision)

    @property
    def caption(self) -> str:
        """Year · place, either left out when unknown; the number when both are."""
        parts = [
            self.year_label if self.year is not None else "",
            self.place.name if self.place else "",
        ]
        return " · ".join(part for part in parts if part) or self.label

    def tag(self, notes: dict["Person", str]) -> None:
        """Tag these people, each with its position note; other tags stay."""
        # a fixed number of queries however many people come
        tagged = {tag.person_id: tag for tag in self.tags.filter(person__in=notes)}
        changed = []
        for person, note in notes.items():
            tag = tagged.get(person.pk)
            if tag and tag.position_note != note:
                tag.position_note = note
                changed.append(tag)
        Tag.objects.bulk_update(changed, ["position_note"])
        # a person another member tagged at the same moment keeps that tag
        Tag.objects.bulk_create(
            [
                Tag(photo=self, person=person, position_note=note)
                for person, note in notes.items()
                if person.pk not in tagged
            ],
            ignore_conflicts=True,
        )


class Tag(models.Model):
    """A person on a photo; the position note says where ("second from the left")."""

    photo = models.ForeignKey(Photo, on_delete=models.CASCADE, related_name="tags")
    person = models.ForeignKey(Person, on_delete=models.PROTECT, related_name="tags")
    position_note = models.CharField(
        _("Where in the photo"), max_length=120, blank=True
    )

    class Meta:
        ordering = ["pk"]
        verbose_name = _("Tag")
        verbose_name_plural = _("Tags")
        constraints = [
            models.UniqueConstraint(fields=["photo", "person"], name="tag_unique")
        ]

    def __str__(self) -> str:
        return f"{self.photo} · {self.person}"

    @staticmethod
    def merged_note(kept: str, other: str) -> str:
        """Two tags of one person on one photo become one (a photo or a person
        merge): the kept tag's note wins, the other's fills a gap."""
        return kept or other


class Comment(models.Model):
    photo = models.ForeignKey(Photo, on_delete=models.CASCADE, related_name="comments")
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="comments"
    )
    text = models.TextField(_("Comment"), max_length=4000)
    created_at = models.DateTimeField(default=timezone.now)
    # NULL is a comment its author never changed
    edited_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["created_at"]
        verbose_name = _("Comment")
        verbose_name_plural = _("Comments")

    def __str__(self) -> str:
        return f"{self.photo} · {self.author}"


class Revision(models.Model):
    """A photo's details as one change left them: year, place, description, tags,
    collections.

    Tags are kept as person names, so a snapshot outlives the person rows it names.
    """

    photo = models.ForeignKey(Photo, on_delete=models.CASCADE, related_name="revisions")
    # NULL is a photo's details before anyone changed them, as imported
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        related_name="revisions",
    )
    created_at = models.DateTimeField(default=timezone.now)
    snapshot = models.JSONField()

    class Meta:
        ordering = ["-pk"]
        verbose_name = _("Revision")
        verbose_name_plural = _("Revisions")

    def __str__(self) -> str:
        return f"{self.photo} · {self.created_at:%Y-%m-%d %H:%M}"

    @property
    def year_label(self) -> str:
        return year_label(self.snapshot["year"], self.snapshot["year_precision"])
