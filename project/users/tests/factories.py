import factory
from django.contrib.auth.hashers import make_password

from ..models import Invite, User


class UserFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = User
        django_get_or_create = ("username",)
        skip_postgeneration_save = True

    username = "bob"
    # no password to log in with: a test that logs in by password sets one
    password = factory.LazyFunction(lambda: make_password(None))


class InviteFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = Invite

    name = "Teta Birutė"
    created_by = factory.SubFactory(UserFactory, username="admin", is_staff=True)
