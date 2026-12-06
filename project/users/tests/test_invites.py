from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse
from django.utils import timezone

from ..models import Invite
from .factories import InviteFactory, UserFactory

pytestmark = pytest.mark.django_db

SIGNUP = {
    "username": "jonas",
    "first_name": "Jonas",
    "last_name": "Jonaitis",
    "password1": "Senas-Albumas-1955",
    "password2": "Senas-Albumas-1955",
}


def test_staff_makes_an_invite_and_sees_its_link(staff_client, staff):
    response = staff_client.post(reverse("users:invites"), {"name": "Dėdė Petras"})

    invite = Invite.objects.get()
    page = staff_client.get(response.url).content.decode()
    assert (invite.name, invite.created_by) == ("Dėdė Petras", staff)
    assert f"http://testserver/pakvietimas/{invite.token}/" in page


@pytest.mark.parametrize(
    "client_name, status", [("member_client", 403), ("client", 302)]
)
def test_only_staff_opens_invites(request, client_name, status):
    response = request.getfixturevalue(client_name).get(reverse("users:invites"))

    assert response.status_code == status


def test_an_open_invite_signs_up_and_logs_in(client):
    invite = InviteFactory()

    response = client.post(reverse("users:invite_signup", args=[invite.token]), SIGNUP)

    invite.refresh_from_db()
    assert response.url == reverse("photos:gallery")
    assert invite.accepted_by.username == "jonas"
    assert client.get(reverse("photos:gallery")).status_code == 200


@pytest.mark.parametrize(
    "closing",
    [
        lambda invite: setattr(invite, "accepted_by", UserFactory(username="x")),
        lambda invite: setattr(
            invite, "created_at", timezone.now() - timedelta(days=31)
        ),
    ],
    ids=["used", "expired"],
)
def test_a_closed_invite_makes_no_user(client, closing):
    invite = InviteFactory()
    closing(invite)
    invite.save()
    users_before = get_user_model().objects.count()

    response = client.post(reverse("users:invite_signup", args=[invite.token]), SIGNUP)

    assert response.status_code == 410
    assert "Pakvietimas nebegalioja" in response.content.decode()
    assert get_user_model().objects.count() == users_before


def test_an_unknown_invite_is_not_found(client):
    response = client.get(reverse("users:invite_signup", args=["nope"]))

    assert response.status_code == 404


def test_login_page_opens_without_login(client):
    response = client.get(reverse("users:login"))

    assert "Prisijungti" in response.content.decode()


def test_every_other_page_asks_for_login(client):
    response = client.get(reverse("photos:gallery"))

    assert response.url.startswith(reverse("users:login"))


def test_an_invite_8_days_old_is_closed(client):
    invite = InviteFactory(created_at=timezone.now() - timedelta(days=8))

    response = client.get(reverse("users:invite_signup", args=[invite.token]))

    assert response.status_code == 410
    assert "Pakvietimas nebegalioja" in response.content.decode()
