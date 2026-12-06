from dataclasses import dataclass

from django.db.models import Count, F, Prefetch, Q, QuerySet

from ...users.models import User
from ..models import (
    Batch,
    Collection,
    Comment,
    Person,
    Photo,
    Place,
    Revision,
    Tag,
)

# decades oldest first, undated last; the photo page steps through the same order
GALLERY_ORDER = (F("year").asc(nulls_last=True), "number")
NEWEST_ORDER = (F("year").desc(nulls_last=True), "number")

# what a tile needs, for the gallery and a person's page
TILE_FIELDS = (
    "number",
    "front_thumb",
    "back_thumb",
    "web_width",
    "web_height",
    "year",
    "year_precision",
    "place__name",
)
# what the full-screen viewer needs
VIEWER_FIELDS = (
    "number",
    "front_web",
    "back_web",
    "year",
    "year_precision",
    "place__name",
)


def order(newest: bool) -> tuple:
    return NEWEST_ORDER if newest else GALLERY_ORDER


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

    def neighbours(
        self, photo: Photo, newest: bool
    ) -> tuple[Photo | None, Photo | None]:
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

    def named(self) -> dict[str, QuerySet]:
        """The people, places and collections on these photos: a name on a hidden
        photo stays out of sight."""
        visible = self.objects
        return {
            key: model.objects.filter(photos__in=visible).distinct()
            for key, model in (
                ("people", Person),
                ("places", Place),
                ("collections", Collection),
            )
        }

    def names(self) -> dict[str, QuerySet]:
        """The names alone of what `named` lists, for suggestions."""
        return {
            key: items.values_list("name", flat=True)
            for key, items in self.named().items()
        }

    def tiles(self, numbers: list[int]) -> list[Photo]:
        """These photos, by number, as tiles."""
        return list(
            self.objects.filter(number__in=numbers)
            .select_related("place")
            .only(*TILE_FIELDS)
            .order_by("number")
        )

    def front_hashes(self) -> list[tuple[int, str]]:
        """(number, front hash) of each photo, in one query."""
        return list(self.objects.values_list("number", "front_hash"))

    def thumbs(self, numbers: list[int]) -> list[Photo]:
        """These photos with their thumbnails, in the order the numbers come."""
        photos = self.objects.filter(number__in=numbers).only(
            "number", "front_thumb", "back_thumb"
        )
        position = {number: i for i, number in enumerate(numbers)}
        return sorted(photos, key=lambda photo: position[photo.number])

    def of_person(self, person: Person) -> QuerySet:
        """The photos this person is tagged on, as tiles in the gallery's order."""
        return (
            self.objects.filter(tags__person=person)
            .select_related("place")
            .only(*TILE_FIELDS)
            .order_by(*GALLERY_ORDER)
        )

    def shows(self, number: int) -> bool:
        """Whether the member may see the photo with this number."""
        return self.objects.filter(number=number).exists()


@dataclass
class PersonModelService:
    """The persons on the photos a member may see."""

    user: User

    @property
    def objects(self) -> QuerySet:
        visible = PhotoModelService(self.user).objects
        return Person.objects.filter(photos__in=visible).distinct()

    @property
    def known(self) -> QuerySet:
        """The persons whose page a member may open: an administrator every one,
        a member those on a photo they may see, so a name seen only on photos
        withheld from them stays unknown."""
        if self.user.is_staff:
            return Person.objects.all()
        return self.objects

    def claimed_by(self, person: Person) -> User | None:
        """The member who said this person is them; None when nobody has."""
        return User.objects.filter(person=person).first()


@dataclass
class CommentModelService:
    """The comments on the photos a member may see."""

    user: User

    @property
    def objects(self) -> QuerySet:
        visible = PhotoModelService(self.user).objects
        return Comment.objects.filter(photo__in=visible).select_related("photo")

    @staticmethod
    def on(photo: Photo) -> QuerySet:
        """A photo's comments with their authors, oldest first."""
        return photo.comments.select_related("author")


@dataclass
class TagModelService:
    """The tags on the photos a member may see."""

    user: User

    @property
    def objects(self) -> QuerySet:
        visible = PhotoModelService(self.user).objects
        return Tag.objects.filter(photo__in=visible).select_related("photo")

    def own_on(self, photo: Photo) -> Tag | None:
        """The tag naming this member on the photo, from its prefetched tags; None
        when they are not on it."""
        mine = [tag for tag in photo.tags.all() if tag.person_id == self.user.person_id]
        return mine[0] if mine else None


class RevisionModelService:
    """Revisions, for administrators only: nothing to scope by member."""

    @staticmethod
    def of(photo: Photo) -> QuerySet:
        """Newest first, with their authors."""
        return photo.revisions.select_related("author")

    @staticmethod
    def of_number(number: int) -> QuerySet:
        return Revision.objects.filter(photo__number=number)


class BatchModelService:
    """The batches, for administrators only: nothing to scope by member."""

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
