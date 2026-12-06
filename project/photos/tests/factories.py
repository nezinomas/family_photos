from datetime import datetime, timezone

import factory

from ..models import Batch, Collection, Comment, Person, Photo, Place, Revision, Tag


class BatchFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = Batch
        django_get_or_create = ("number",)

    number = 1
    with_backs = True
    scanned_at = datetime(2026, 12, 1, 18, 30, tzinfo=timezone.utc)


class PhotoFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = Photo

    number = factory.Sequence(lambda n: n + 1)
    batch = factory.SubFactory(BatchFactory)
    status = Photo.Status.OK
    front = factory.LazyAttribute(lambda o: f"photos/{o.number:04d}/front.jpg")
    front_web = factory.LazyAttribute(lambda o: f"photos/{o.number:04d}/front_web.jpg")
    front_thumb = factory.LazyAttribute(
        lambda o: f"photos/{o.number:04d}/front_thumb.jpg"
    )
    back = factory.LazyAttribute(lambda o: f"photos/{o.number:04d}/back.jpg")
    back_web = factory.LazyAttribute(lambda o: f"photos/{o.number:04d}/back_web.jpg")
    back_thumb = factory.LazyAttribute(
        lambda o: f"photos/{o.number:04d}/back_thumb.jpg"
    )
    web_width = 1600
    web_height = 1067
    published = True


class PersonFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = Person
        django_get_or_create = ("name",)

    name = "Ona Petrauskienė"


class PlaceFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = Place
        django_get_or_create = ("name",)

    name = "Kaunas"


class CommentFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = Comment

    photo = factory.SubFactory(PhotoFactory)
    author = factory.SubFactory("project.users.tests.factories.UserFactory")
    text = "Čia mano močiutė"


class TagFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = Tag

    photo = factory.SubFactory(PhotoFactory)
    person = factory.SubFactory(PersonFactory)


class CollectionFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = Collection
        django_get_or_create = ("name",)

    name = "Klasiokai"


class RevisionFactory(factory.django.DjangoModelFactory):
    """A photo's details as a revision kept them; no author, as a first edit's
    baseline has none."""

    class Meta:
        model = Revision

    photo = factory.SubFactory(PhotoFactory)
    snapshot = factory.LazyFunction(dict)
