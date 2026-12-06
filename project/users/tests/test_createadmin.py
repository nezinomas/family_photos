import re
from io import StringIO

import pytest
from django.core.management import CommandError, call_command
from django.test import Client

from ..models import User
from .factories import UserFactory

pytestmark = pytest.mark.django_db

SITE = "https://nuotraukos.example.lt"


def run(username):
    out = StringIO()
    call_command("createadmin", username, stdout=out)
    return out.getvalue()


def test_createadmin_makes_the_first_administrator(settings):
    settings.SITE_URL = SITE

    run("ona")

    user = User.objects.get()
    assert (user.username, user.is_staff, user.is_superuser) == ("ona", True, False)
    assert not user.has_usable_password()


def test_createadmin_prints_a_login_link_from_the_site_url(settings):
    settings.SITE_URL = SITE + "/"

    out = run("ona")

    url = re.search(r"https://\S+", out).group()
    assert url.startswith(SITE + "/prisijungimas/")
    client = Client()
    client.post(url.removeprefix(SITE))
    assert client.session["_auth_user_id"] == str(User.objects.get().pk)


def nobody():
    pass


def a_member():
    UserFactory(username="jonas")


def an_administrator_with_a_password():
    run("ona")
    user = User.objects.get()
    user.set_password("Senas-Albumas-1955")
    user.save()


@pytest.mark.parametrize(
    ("before", "username", "refusal"),
    [
        (a_member, "ona", "A user already exists"),
        (an_administrator_with_a_password, "ona", "A user already exists"),
        (nobody, "ona jonaitė!", "Įveskite korektišką vartotojo vardą"),
    ],
)
def test_createadmin_refuses_and_changes_no_one(before, username, refusal):
    before()
    users = list(User.objects.values_list("username", "password"))

    with pytest.raises(CommandError, match=refusal):
        run(username)

    assert list(User.objects.values_list("username", "password")) == users


def test_createadmin_prints_a_new_link_until_the_password_is_set():
    first = re.search(r"http\S+", run("ona")).group()

    second = re.search(r"http\S+", run("ona")).group()

    assert first != second
    assert User.objects.count() == 1
