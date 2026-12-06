from dataclasses import dataclass

from django.db.models import Count, F, Prefetch, Q, QuerySet

from ...users.models import User
from ..models import Batch, Collection, Comment, Person, Photo, Place, Tag
from .gallery import GALLERY_ORDER, TILE_FIELDS, order


@dataclass
class PhotoModelService:
    """The photos a member may see, and what the pages ask of them."""

    user: User

    @property
    def objects(self) -> QuerySet:
        return Photo.objects.visible_to(self.user)

    def for_page(self) -> QuerySet:
        """With the place, the tagged people and the collections the page shows."""
        return self.objects.select_related("place").prefetch_related(
            Prefetch("tags", queryset=Tag.objects.select_related("person")),
            "collections",
        )

    def neighbours(self, photo: Photo, newest: bool) -> tuple[Photo | None, ...]:
        """The photos before and after this one in the gallery's order; None at
        either end."""
        before, after = _sides(photo, newest)
        backwards = F("year").asc if newest else F("year").desc
        previous = (
            self.objects.filter(before)
            .order_by(backwards(nulls_first=True), "-number")
            .first()
        )
        following = self.objects.filter(after).order_by(*order(newest)).first()
        return previous, following

    def names(self) -> dict:
        """The people, places and collections on these photos, for suggestions: a
        name on a hidden photo stays out of sight."""
        visible = self.objects
        return {
            key: model.objects.filter(photos__in=visible)
            .distinct()
            .values_list("name", flat=True)
            for key, model in (
                ("people", Person),
                ("places", Place),
                ("collections", Collection),
            )
        }

    def tiles(self, numbers: list[int]) -> list[Photo]:
        """These photos, by number, as tiles."""
        return list(
            self.objects.filter(number__in=numbers)
            .only(*TILE_FIELDS)
            .order_by("number")
        )

    def front_hashes(self) -> list[tuple[int, int, str]]:
        """(pk, number, front hash) of each photo, in one query."""
        return list(self.objects.values_list("pk", "number", "front_hash"))

    def thumbs(self, numbers: list[int]) -> list[Photo]:
        """These photos with their thumbnails, in the order the numbers come."""
        photos = self.objects.filter(number__in=numbers).only(
            "number", "front_thumb", "back_thumb"
        )
        place = {number: i for i, number in enumerate(numbers)}
        return sorted(photos, key=lambda photo: place[photo.number])

    def of_person(self, person: Person) -> QuerySet:
        """The photos this person is tagged on, as tiles in the gallery's order."""
        return (
            self.objects.filter(tags__person=person)
            .select_related("place")
            .only(*TILE_FIELDS)
            .order_by(*GALLERY_ORDER)
        )


@dataclass
class PersonModelService:
    """The persons on the photos a member may see."""

    user: User

    @property
    def objects(self) -> QuerySet:
        visible = Photo.objects.visible_to(self.user)
        return Person.objects.filter(photos__in=visible).distinct()

    @staticmethod
    def claimed_by(person: Person) -> User | None:
        """The member who said this person is them; None when nobody has."""
        return User.objects.filter(person=person).first()


@dataclass
class CommentModelService:
    """The comments on the photos a member may see."""

    user: User

    @property
    def objects(self) -> QuerySet:
        visible = Photo.objects.visible_to(self.user)
        return Comment.objects.filter(photo__in=visible).select_related("photo")


@dataclass
class TagModelService:
    """The tags on the photos a member may see."""

    user: User

    @property
    def objects(self) -> QuerySet:
        visible = Photo.objects.visible_to(self.user)
        return Tag.objects.filter(photo__in=visible).select_related("photo")


class BatchModelService:
    """The batches, for administrators."""

    @staticmethod
    def with_counts() -> QuerySet:
        """Every batch, newest first, with its photos counted: all, those members do
        not see, and those with a problem."""
        return Batch.objects.order_by("-number").annotate(
            total=Count("photos"),
            hidden=Count(
                "photos",
                filter=Q(photos__published=False) | Q(photos__hidden_at__isnull=False),
            ),
            problems=Count(
                "photos",
                filter=Q(
                    photos__status__in=[
                        Photo.Status.BACK_MISSING,
                        Photo.Status.BACK_WITHOUT_FRONT,
                    ]
                ),
            ),
        )


def _sides(photo: Photo, newest: bool) -> tuple[Q, Q]:
    """The photos before and after this one in the gallery's order."""
    if photo.year is None:
        undated = Q(year__isnull=True)
        return (
            Q(year__isnull=False) | undated & Q(number__lt=photo.number),
            undated & Q(number__gt=photo.number),
        )
    same_year = Q(year=photo.year)
    earlier, later = Q(year__lt=photo.year), Q(year__gt=photo.year)
    if newest:
        earlier, later = later, earlier
    return (
        earlier | same_year & Q(number__lt=photo.number),
        later | Q(year__isnull=True) | same_year & Q(number__gt=photo.number),
    )
