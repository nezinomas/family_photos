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


def test_createadmin_refuses_when_a_user_exists():
    UserFactory(username="jonas")

    with pytest.raises(CommandError, match="A user already exists"):
        run("ona")

    assert list(User.objects.values_list("username", flat=True)) == ["jonas"]


def test_createadmin_refuses_an_invalid_username():
    with pytest.raises(CommandError, match="Įveskite korektišką vartotojo vardą"):
        run("ona jonaitė!")

    assert not User.objects.exists()


def test_createadmin_prints_a_new_link_until_the_password_is_set():
    first = re.search(r"http\S+", run("ona")).group()

    second = re.search(r"http\S+", run("ona")).group()

    assert first != second
    assert User.objects.count() == 1


def test_createadmin_refuses_once_the_administrator_has_a_password():
    run("ona")
    user = User.objects.get()
    user.set_password("Senas-Albumas-1955")
    user.save()

    with pytest.raises(CommandError, match="A user already exists"):
        run("ona")
