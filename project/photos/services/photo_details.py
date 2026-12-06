from dataclasses import dataclass, field

from django.db import transaction

from ..models import Collection, Photo, Place, Tag


@dataclass(frozen=True)
class PhotoDetails:
    """A photo's details as a member wrote them or a revision kept them; people
    and collections by name, so a snapshot outlives the rows it names."""

    year: int | None
    year_precision: str
    description: str
    place: str
    # (name, position note); the first row naming a person wins
    tags: list[tuple[str, str]]
    collections: list[str]

    @classmethod
    def from_snapshot(cls, snapshot: dict) -> "PhotoDetails":
        return cls(
            year=snapshot["year"],
            year_precision=snapshot["year_precision"],
            description=snapshot["description"],
            place=snapshot["place"],
            tags=[(name, note) for name, note in snapshot["tags"]],
            # a revision from before collections says nothing about them
            collections=snapshot.get("collections", []),
        )


@dataclass(frozen=True)
class Seen:
    """The people and collections the writer saw on the photo: only these can be
    taken off, so one another member added meanwhile stays."""

    tags: list[str] = field(default_factory=list)
    collections: list[str] = field(default_factory=list)

    @classmethod
    def all_on(cls, photo: Photo, collections: bool = True) -> "Seen":
        """All a photo's people, and its collections unless left out, for a
        writer who replaces them."""
        names = photo.collections.values_list("name", flat=True)
        return cls(
            tags=list(photo.tags.values_list("person__name", flat=True)),
            collections=list(names) if collections else [],
        )


@dataclass
class PhotoDetailsSave:
    """A photo's year, place, description, tags and collections written; tags and
    collections are added, and taken off only where `seen` had them."""

    photo: Photo
    details: PhotoDetails

    @classmethod
    def run(cls, photo: Photo, details: PhotoDetails, seen: Seen) -> None:
        save = cls(photo, details)
        with transaction.atomic():
            save._details()
            save._tags(seen.tags)
            save._collections(seen.collections)

    def _details(self) -> None:
        photo, details = self.photo, self.details
        photo.year = details.year
        photo.year_precision = details.year_precision
        photo.description = details.description
        photo.place = Place.objects.one(details.place)
        # only these: an administrator may hide the photo meanwhile
        photo.save(update_fields=Photo.DETAIL_FIELDS)

    def _tags(self, seen: list[str]) -> None:
        notes = Tag.notes_by_person(self.details.tags)
        gone = self.photo.tags.filter(person__name__in=seen)
        gone.exclude(person__in=notes).delete()
        self.photo.tag(notes)

    def _collections(self, seen: list[str]) -> None:
        kept = set(Collection.objects.named(self.details.collections))
        gone = set(Collection.objects.filter(name__in=seen)) - kept
        self.photo.collections.remove(*gone)
        self.photo.collections.add(*kept)
