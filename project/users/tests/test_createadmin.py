import pytest
from django.core.management import CommandError, call_command

from ..models import User
from .factories import UserFactory

pytestmark = pytest.mark.django_db

PASSWORD = "Senas-Albumas-1955"


@pytest.fixture()
def typed(monkeypatch):
    answers = []
    monkeypatch.setattr(
        "project.users.management.commands.createadmin.getpass",
        lambda prompt: answers.pop(0),
    )
    return answers


def test_createadmin_makes_the_first_administrator(typed):
    typed.extend([PASSWORD, PASSWORD])

    call_command("createadmin", "ona")

    user = User.objects.get()
    assert (user.username, user.is_staff, user.is_superuser) == ("ona", True, False)
    assert user.check_password(PASSWORD)


def test_createadmin_refuses_when_a_user_exists(typed):
    UserFactory(username="jonas")
    typed.extend([PASSWORD, PASSWORD])

    with pytest.raises(CommandError):
        call_command("createadmin", "ona")

    assert list(User.objects.values_list("username", flat=True)) == ["jonas"]


def test_createadmin_refuses_passwords_that_differ(typed):
    typed.extend([PASSWORD, "kitas"])

    with pytest.raises(CommandError):
        call_command("createadmin", "ona")

    assert not User.objects.exists()


def test_createadmin_refuses_a_weak_password(typed):
    typed.extend(["123", "123"])

    with pytest.raises(CommandError):
        call_command("createadmin", "ona")

    assert not User.objects.exists()


def test_createadmin_refuses_an_invalid_username(typed):
    typed.extend([PASSWORD, PASSWORD])

    with pytest.raises(CommandError):
        call_command("createadmin", "ona jonaitė!")

    assert not User.objects.exists()
