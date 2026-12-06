import re
from datetime import timedelta
from uuid import uuid4

import pytest
from django.contrib.auth import get_user_model
from django.db import connection
from django.test.utils import CaptureQueriesContext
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


def test_an_invite_link_starts_with_the_sites_own_address(staff_client, settings):
    settings.SITE_URL = "https://albumas.example/"
    invite = InviteFactory()

    page = staff_client.get(reverse("users:invites")).content.decode()

    assert f"https://albumas.example/pakvietimas/{invite.token}/" in page


@pytest.mark.parametrize(
    ("client_name", "status"), [("member_client", 403), ("client", 302)]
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
    assert client.session["_auth_user_id"] == str(invite.accepted_by.pk)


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


def test_a_revoked_invite_says_so_and_makes_no_user(client):
    invite = InviteFactory(revoked_at=timezone.now())
    users_before = get_user_model().objects.count()

    response = client.post(reverse("users:invite_signup", args=[invite.token]), SIGNUP)

    assert response.status_code == 410
    assert "Šis pakvietimas atšauktas." in response.content.decode()
    assert get_user_model().objects.count() == users_before


def test_staff_revokes_an_open_invite(staff_client):
    invite = InviteFactory()

    response = staff_client.post(reverse("users:invite_revoke", args=[invite.pk]))

    invite.refresh_from_db()
    assert response.url == reverse("users:invites")
    assert invite.revoked_at is not None
    assert "Atšauktas" in staff_client.get(response.url).content.decode()


def test_a_used_invite_cannot_be_revoked(staff_client):
    invite = InviteFactory(accepted_by=UserFactory(username="x"))

    staff_client.post(reverse("users:invite_revoke", args=[invite.pk]))

    invite.refresh_from_db()
    assert invite.revoked_at is None


def test_a_member_cannot_revoke(member_client):
    invite = InviteFactory()

    response = member_client.post(reverse("users:invite_revoke", args=[invite.pk]))

    invite.refresh_from_db()
    assert response.status_code == 403
    assert invite.revoked_at is None


def test_a_signup_rechecks_the_invite_inside_its_transaction(client, meanwhile):
    invite = InviteFactory()
    # revoked after the page read the invite, before the signup reads it again
    meanwhile(
        "SELECT users_invite.",
        lambda: Invite.objects.filter(pk=invite.pk).update(revoked_at=timezone.now()),
        nth=2,
    )
    users_before = get_user_model().objects.count()

    response = client.post(reverse("users:invite_signup", args=[invite.token]), SIGNUP)

    assert response.status_code == 410
    assert get_user_model().objects.count() == users_before


def test_an_open_invite_link_has_a_copy_button(staff_client):
    InviteFactory()

    page = staff_client.get(reverse("users:invites")).content.decode()

    assert "data-copy-button" in page
    assert "Kopijuoti" in page
    assert "Nukopijuota" in page
    assert "js/copy_link.js" in page


def test_invites_queries_do_not_grow_with_invites(staff_client):
    def count(invites: int) -> int:
        for _ in range(invites):
            creator = UserFactory(username=f"admin {uuid4()}", is_staff=True)
            joined = UserFactory(username=f"narys {uuid4()}")
            InviteFactory(created_by=creator, accepted_by=joined)
            InviteFactory(created_by=creator)
        with CaptureQueriesContext(connection) as queries:
            staff_client.get(reverse("users:invites"))
        return len(queries)

    assert count(2) == count(4)


def test_an_invite_without_a_name_is_refused(staff_client):
    response = staff_client.post(reverse("users:invites"), {"name": ""})

    assert response.status_code == 200
    assert response.context["form"].errors["name"] == ["Šis laukas yra privalomas."]
    assert not Invite.objects.exists()


@pytest.mark.parametrize(
    ("make", "state", "linked"),
    [
        (lambda: InviteFactory(), "Galioja iki", True),
        (lambda: InviteFactory(revoked_at=timezone.now()), "Atšauktas", False),
        (
            lambda: InviteFactory(created_at=timezone.now() - timedelta(days=8)),
            "Pasibaigė",
            False,
        ),
        (
            lambda: InviteFactory(accepted_by=UserFactory(username="jonas")),
            "Prisijungė kaip jonas",
            False,
        ),
    ],
)
def test_each_invite_shows_its_state_and_a_link_only_while_open(
    staff_client, make, state, linked
):
    invite = make()

    page = staff_client.get(reverse("users:invites")).content.decode()

    cells = re.search(
        rf"<tr>\s*<td>{invite.name}</td>\s*<td[^>]*>(.*?)</td>\s*<td[^>]*>\s*(.*?)\s*</td>",
        page,
        re.S,
    )
    link, words = cells.groups()
    assert (invite.token in link, words[: len(state)]) == (linked, state)


def test_on_a_phone_each_cell_names_its_column(staff_client):
    InviteFactory(name="Ona")

    page = staff_client.get(reverse("users:invites")).content.decode()

    assert re.findall(r'<td data-label="([^"]+)">', page) == ["Nuoroda", "Būsena"]
    assert '<th><span class="visually-hidden">Veiksmai</span></th>' in page


@pytest.mark.parametrize(
    ("days", "said"),
    [(7, "per 7 dienas"), (14, "per 14 dienų"), (21, "per 21 dieną")],
)
def test_the_page_says_how_long_an_invite_lasts(staff_client, settings, days, said):
    settings.INVITE_VALID_DAYS = days

    page = staff_client.get(reverse("users:invites")).content.decode()

    assert f"Ja galima pasinaudoti vieną kartą {said}." in page
