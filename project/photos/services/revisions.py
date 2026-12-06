from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass

from django.db import transaction
from django.db.models import Prefetch, QuerySet

from ...users.models import User
from ..models import Collection, Person, Photo, Place, Revision, Tag


def snapshots(photos: QuerySet) -> dict[int, dict]:
    """Each photo's details as a revision keeps them, in a fixed number of queries."""
    rows = photos.select_related("place").prefetch_related(
        Prefetch("tags", queryset=Tag.objects.select_related("person")),
        "collections",
    )
    return {photo.pk: _snapshot(photo) for photo in rows}


def _snapshot(photo: Photo) -> dict:
    return {
        "year": photo.year,
        "year_precision": photo.year_precision,
        "place": photo.place.name if photo.place else "",
        "description": photo.description,
        # sorted, so the same people in another order are no change
        "tags": sorted(
            [tag.person.name, tag.position_note] for tag in photo.tags.all()
        ),
        "collections": sorted(c.name for c in photo.collections.all()),
    }


@dataclass
class RevisionRecord:
    """A change to photos' details, recorded as one revision on each photo it changed.

    A photo's first revision is preceded by one with no author: its details as they
    were before, so the first change can be undone too.
    """

    author: User
    before: dict[int, dict]
    baselines: list[Revision]
    always: bool = False

    @classmethod
    @contextmanager
    def around(
        cls, photos: QuerySet, author: User, always: bool = False
    ) -> Iterator[None]:
        """Record the change made inside; with `always`, a revision on each photo
        even when its details stay the same."""
        with transaction.atomic():
            # locked, so two first edits at once do not both write a baseline
            ids = list(photos.select_for_update().values_list("pk", flat=True))
            before = snapshots(Photo.objects.filter(pk__in=ids))
            record = cls(author, before, [], always)
            record._write_baselines()
            yield
            record._write()

    def _write_baselines(self):
        # written before the change, so a change that rewrites revisions (a person
        # merge) rewrites these too; dropped again for photos it leaves as they were
        recorded = set(
            Revision.objects.filter(photo__in=self.before).values_list(
                "photo", flat=True
            )
        )
        self.baselines = Revision.objects.bulk_create(
            Revision(photo_id=pk, snapshot=details)
            for pk, details in self.before.items()
            if pk not in recorded
        )

    def _write(self):
        after = snapshots(Photo.objects.filter(pk__in=self.before))
        changed = {
            pk
            for pk, details in self.before.items()
            if self.always or after[pk] != details
        }
        # only the baselines: the change may have brought other revisions (a merge)
        Revision.objects.filter(
            pk__in=[row.pk for row in self.baselines if row.photo_id not in changed]
        ).delete()
        # a baseline the change rewrote to its own result (a merge) says nothing
        same = [
            row.pk
            for row in Revision.objects.filter(pk__in=[b.pk for b in self.baselines])
            if row.snapshot == after[row.photo_id]
        ]
        Revision.objects.filter(pk__in=same).delete()
        Revision.objects.bulk_create(
            Revision(photo_id=pk, author=self.author, snapshot=after[pk])
            for pk in sorted(changed)
        )


@dataclass
class RevisionRestore:
    """A photo's details put back as a revision kept them; the restore is a revision."""

    revision: Revision

    @classmethod
    def run(cls, revision: Revision, author: User):
        photos = Photo.objects.filter(pk=revision.photo_id)
        with RevisionRecord.around(photos, author):
            cls(revision)._apply(photos.get())

    def _apply(self, photo: Photo):
        details = self.revision.snapshot
        photo.year = details["year"]
        photo.year_precision = details["year_precision"]
        photo.description = details["description"]
        place = details["place"]
        photo.place = Place.objects.named([place])[0] if place else None
        photo.save(update_fields=["year", "year_precision", "description", "place"])

        # names, not rows: a person merge renames them in every snapshot
        names = [name for name, _ in details["tags"]]
        notes = {}
        for person, (_, note) in zip(
            Person.objects.named(names), details["tags"], strict=True
        ):
            notes.setdefault(person, note)
        photo.retag(notes)
        # a revision from before collections says nothing about them
        if "collections" in details:
            photo.collections.set(Collection.objects.named(details["collections"]))
