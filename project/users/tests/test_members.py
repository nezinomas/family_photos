import pytest
from django.test import Client
from django.urls import reverse

from ...photos.tests.factories import PersonFactory
from .factories import InviteFactory, UserFactory
from .helpers import give_password

pytestmark = pytest.mark.django_db


def act(client, action, user):
    return client.post(reverse(f"users:member_{action}", args=[user.pk]))


def test_staff_sees_every_member(staff_client):
    UserFactory(username="ona", first_name="Ona")
    UserFactory(username="jonas", is_active=False)

    content = staff_client.get(reverse("users:members")).content.decode()

    assert "Nariai" in content
    assert "Ona" in content
    assert "jonas" in content
    assert "Išjungta" in content


@pytest.mark.parametrize(
    ("client_name", "status"), [("member_client", 403), ("client", 302)]
)
def test_only_staff_opens_members(request, client_name, status):
    response = request.getfixturevalue(client_name).get(reverse("users:members"))

    assert response.status_code == status


def test_a_member_cannot_promote(member_client, member):
    response = act(member_client, "promote", member)

    member.refresh_from_db()
    assert response.status_code == 403
    assert not member.is_staff


def test_a_promoted_member_reaches_members(staff_client, client, member):
    act(staff_client, "promote", member)

    client.force_login(member)
    page = client.get(reverse("users:members")).content.decode()
    assert '<h1 class="page-title">Nariai</h1>' in page


def test_a_demoted_administrator_loses_members(staff_client, client):
    other = UserFactory(username="petras", is_staff=True)

    act(staff_client, "demote", other)

    client.force_login(other)
    assert client.get(reverse("users:members")).status_code == 403


def test_a_deactivated_member_cannot_log_in(staff_client, client, member):
    login = give_password(member, "Kastonai-1958")

    act(staff_client, "deactivate", member)

    member.refresh_from_db()
    assert not member.is_active
    assert client.login(**login) is False


def test_a_deactivated_members_session_ends(staff_client, member):
    theirs = Client()
    theirs.force_login(member)

    act(staff_client, "deactivate", member)

    assert theirs.get(reverse("photos:gallery")).status_code == 302


def test_a_deactivated_member_lets_go_of_their_person(staff_client):
    jonas = PersonFactory(name="Jonas")
    gone = UserFactory(username="jonas", person=jonas)

    act(staff_client, "deactivate", gone)

    gone.refresh_from_db()
    assert gone.person is None


def test_a_deactivated_member_cannot_be_promoted(staff_client):
    gone = UserFactory(username="jonas", is_active=False)

    response = act(staff_client, "promote", gone)

    gone.refresh_from_db()
    assert response.status_code == 404
    assert not gone.is_staff


@pytest.mark.parametrize("action", ["demote", "deactivate"])
def test_the_last_administrator_cannot_be_removed(staff_client, staff, action):
    response = act(staff_client, action, staff)

    staff.refresh_from_db()
    page = staff_client.get(response.url).content.decode()
    assert (staff.is_staff, staff.is_active) == (True, True)
    assert "Paskutinio administratoriaus pašalinti negalima." in page


@pytest.mark.parametrize("action", ["demote", "deactivate"])
def test_an_administrator_cannot_remove_themselves(staff_client, staff, action):
    UserFactory(username="petras", is_staff=True)

    response = act(staff_client, action, staff)

    staff.refresh_from_db()
    page = staff_client.get(response.url).content.decode()
    assert (staff.is_staff, staff.is_active) == (True, True)
    assert "Savo paskyros keisti negalima." in page


def test_members_page_queries_do_not_grow(staff_client, django_assert_max_num_queries):
    for name in ["a", "b"]:
        UserFactory(username=name)
    with django_assert_max_num_queries(10) as two:
        staff_client.get(reverse("users:members"))
    for name in ["c", "d", "e", "f"]:
        UserFactory(username=name)

    with django_assert_max_num_queries(len(two.captured_queries)):
        staff_client.get(reverse("users:members"))


def test_deactivating_an_administrator_revokes_their_open_invites(staff_client):
    other = UserFactory(username="petras", is_staff=True)
    invite = InviteFactory(created_by=other)

    act(staff_client, "deactivate", other)

    invite.refresh_from_db()
    other.refresh_from_db()
    assert invite.revoked_at is not None
    assert not other.is_staff


def test_staff_reactivates_a_member_as_a_plain_member(staff_client):
    gone = UserFactory(username="ona", is_active=False)
    page = staff_client.get(reverse("users:members")).content.decode()

    response = act(staff_client, "reactivate", gone)

    gone.refresh_from_db()
    assert "Įjungti paskyrą" in page
    assert response.url == reverse("users:members")
    assert (gone.is_active, gone.is_staff) == (True, False)


def test_a_reactivated_member_comes_back_only_through_a_login_link(
    staff_client, member
):
    login = give_password(member, "Kastonai-1958")
    theirs = Client()
    theirs.force_login(member)

    act(staff_client, "deactivate", member)
    act(staff_client, "reactivate", member)

    assert theirs.get(reverse("photos:gallery")).status_code == 302
    assert Client().login(**login) is False


def test_a_member_cannot_reactivate(member_client):
    gone = UserFactory(username="jonas", is_active=False)

    response = act(member_client, "reactivate", gone)

    gone.refresh_from_db()
    assert response.status_code == 403
    assert not gone.is_active


def test_an_active_member_cannot_be_reactivated(staff_client, member):
    assert act(staff_client, "reactivate", member).status_code == 404
