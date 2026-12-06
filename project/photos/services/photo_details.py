from dataclasses import dataclass

from django.db import transaction

from ..models import Collection, Person, Photo, Place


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
    def of(cls, photo: Photo) -> "PhotoDetails":
        """A photo's details as stored, its people in the order they were tagged."""
        return cls(
            year=photo.year,
            year_precision=photo.year_precision,
            description=photo.description,
            place=photo.place.name if photo.place_id else "",
            tags=[
                (tag.person.name, tag.position_note)
                for tag in photo.tags.select_related("person")
            ],
            collections=[c.name for c in photo.collections.all()],
        )

    @classmethod
    def from_snapshot(cls, snapshot: dict) -> "PhotoDetails":
        return cls(
            year=snapshot["year"],
            year_precision=snapshot["year_precision"],
            description=snapshot["description"],
            place=snapshot["place"],
            tags=[(name, note) for name, note in snapshot["tags"]],
            collections=snapshot.get("collections", []),
        )


@dataclass(frozen=True)
class Seen:
    """The people and collections the writer saw on the photo: only these can be
    taken off, so one another member added meanwhile stays."""

    tags: list[str]
    collections: list[str]

    @classmethod
    def all_on(cls, photo: Photo) -> "Seen":
        """All a photo's people and collections, for a writer who replaces them."""
        return cls(
            tags=list(photo.tags.values_list("person__name", flat=True)),
            collections=list(photo.collections.values_list("name", flat=True)),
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
        # no name: the place is not known
        photo.place = Place.objects.one(details.place) if details.place else None
        # only these: an administrator may hide the photo meanwhile
        photo.save(update_fields=Photo.DETAIL_FIELDS)

    def _tags(self, seen: list[str]) -> None:
        notes = _notes_by_person(self.details.tags)
        gone = self.photo.tags.filter(person__name__in=seen)
        gone.exclude(person__in=notes).delete()
        self.photo.tag(notes)

    def _collections(self, seen: list[str]) -> None:
        kept = set(Collection.objects.named(self.details.collections))
        gone = set(Collection.objects.filter(name__in=seen)) - kept
        self.photo.collections.remove(*gone)
        self.photo.collections.add(*kept)


def _notes_by_person(rows: list[tuple[str, str]]) -> dict[Person, str]:
    """(name, note) rows as each person once with a note, made when missing; the
    first row naming a person wins."""
    people = Person.objects.named([name for name, _note in rows])
    notes = {}
    for person, (_name, note) in zip(people, rows, strict=True):
        notes.setdefault(person, note)
    return notes
