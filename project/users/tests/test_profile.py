from datetime import datetime, timezone

import pytest
from django.db import IntegrityError, transaction
from django.urls import reverse

from ..forms import ProfileForm
from ..models import User
from .factories import InviteFactory, UserFactory
from .helpers import give_password

pytestmark = pytest.mark.django_db

PASSWORD = "Kastonai-1958"


@pytest.fixture
def known_password(member):
    # before member_client logs in: a new password ends older sessions
    give_password(member, PASSWORD)


SIGNUP = {
    "username": "ona",
    "first_name": "Ona",
    "last_name": "",
    "password1": "Senas-Albumas-1955",
    "password2": "Senas-Albumas-1955",
}


def signup(client, **fields):
    invite = InviteFactory()
    url = reverse("users:invite_signup", args=[invite.token])
    return client.post(url, {**SIGNUP, **fields})


def test_signup_offers_an_optional_email(client):
    invite = InviteFactory()

    page = client.get(reverse("users:invite_signup", args=[invite.token]))

    assert "El. paštas (nebūtinas)" in page.content.decode()


def test_signup_saves_the_email(client):
    signup(client, email="ona@example.com")

    assert User.objects.get(username="ona").email == "ona@example.com"


def test_signup_without_email_stores_none(client):
    signup(client, email="")

    assert User.objects.get(username="ona").email is None


def test_an_email_is_unique_in_any_letter_case(client):
    UserFactory(username="jonas", email="ona@example.com")

    response = signup(client, email="Ona@Example.com")

    assert "Narys su šiuo el. pašto adresu jau yra." in response.content.decode()
    assert not User.objects.filter(username="ona").exists()


def test_a_member_changes_their_email_on_profile(known_password, member_client, member):
    page = member_client.get(reverse("users:profile")).content.decode()

    response = member_client.post(
        reverse("users:profile"), {"email": "ona@example.com", "password": PASSWORD}
    )

    member.refresh_from_db()
    assert "Profilis" in page
    assert response.status_code == 302
    assert member.email == "ona@example.com"


def test_a_profile_save_keeps_a_digest_run_made_meanwhile(
    known_password, member_client, member, monkeypatch
):
    sent = datetime(2026, 12, 6, tzinfo=timezone.utc)
    check = ProfileForm.clean_password

    def digest_runs_meanwhile(form):
        User.objects.filter(pk=member.pk).update(digest_sent_at=sent)
        return check(form)

    monkeypatch.setattr(ProfileForm, "clean_password", digest_runs_meanwhile)

    member_client.post(
        reverse("users:profile"), {"email": "ona@example.com", "password": PASSWORD}
    )

    member.refresh_from_db()
    assert (member.email, member.digest_sent_at) == ("ona@example.com", sent)


def test_profile_keeps_ones_own_email(known_password, member_client, member):
    member.email = "ona@example.com"
    member.save()

    member_client.post(
        reverse("users:profile"), {"email": "ONA@example.com", "password": PASSWORD}
    )

    member.refresh_from_db()
    assert member.email == "ONA@example.com"


def test_profile_clears_the_email_to_none(known_password, member_client, member):
    member.email = "ona@example.com"
    member.save()

    member_client.post(reverse("users:profile"), {"email": "", "password": PASSWORD})

    member.refresh_from_db()
    assert member.email is None


@pytest.mark.mariadb
def test_mariadb_keeps_many_members_without_email_and_one_per_address():
    UserFactory(username="a", email=None)
    UserFactory(username="b", email=None)
    UserFactory(username="c", email="ona@example.com")

    with pytest.raises(IntegrityError, match="Duplicate entry"), transaction.atomic():
        UserFactory(username="d", email="ONA@example.com")


@pytest.mark.parametrize("password", ["", "wrong"])
def test_changing_the_email_needs_the_current_password(member_client, member, password):
    response = member_client.post(
        reverse("users:profile"), {"email": "kitas@example.com", "password": password}
    )

    member.refresh_from_db()
    assert member.email is None
    assert "Dabartinis slaptažodis" in response.content.decode()


def test_a_wrong_password_says_so(member_client):
    response = member_client.post(
        reverse("users:profile"), {"email": "kitas@example.com", "password": "wrong"}
    )

    assert "Neteisingas slaptažodis." in response.content.decode()
