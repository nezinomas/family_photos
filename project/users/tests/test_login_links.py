from datetime import timedelta

import pytest
from django.core import mail
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from ..models import LoginLink
from ..services.login_links import LoginLinkIssue
from .factories import UserFactory
from .helpers import give_password

pytestmark = pytest.mark.django_db

NEW = "Naujas-Albumas-1960"
OLD = "Senas-Albumas-1955"


def link_url(user):
    return reverse("users:login_link", args=[LoginLinkIssue.run(user)])


def logged_in_as(client):
    return client.session.get("_auth_user_id")


def test_staff_makes_a_login_link_on_members(staff_client, member):
    members = staff_client.get(reverse("users:members")).content.decode()

    response = staff_client.post(reverse("users:member_login_link", args=[member.pk]))

    page = response.content.decode()
    assert "Prisijungimo nuoroda" in members
    assert "http://testserver/prisijungimas/" in page
    assert LoginLink.objects.get().user == member


def test_a_login_link_starts_with_the_sites_own_address(staff_client, member, settings):
    settings.SITE_URL = "https://albumas.example/"

    response = staff_client.post(reverse("users:member_login_link", args=[member.pk]))

    assert "https://albumas.example/prisijungimas/" in response.content.decode()


def test_a_member_cannot_make_a_login_link(member_client, member):
    response = member_client.post(reverse("users:member_login_link", args=[member.pk]))

    assert response.status_code == 403
    assert not LoginLink.objects.exists()


def test_a_login_links_get_does_not_log_in(client, member):
    page = client.get(link_url(member))

    assert page.status_code == 200
    assert "Prisijungsite kaip ona" in page.content.decode()
    assert logged_in_as(client) is None


def test_a_login_links_post_logs_in_once_then_sets_a_password(client, member):
    url = link_url(member)

    response = client.post(url)
    again = Client().post(url)

    assert logged_in_as(client) == str(member.pk)
    assert response.url == reverse("users:password_set")
    assert again.status_code == 410
    assert "Ši nuoroda nebegalioja." in again.content.decode()


def test_after_a_login_link_the_member_sets_a_password_without_the_old_one(
    client, member
):
    client.post(link_url(member))

    response = client.post(
        reverse("users:password_set"), {"new_password1": NEW, "new_password2": NEW}
    )

    member.refresh_from_db()
    assert response.status_code == 302
    assert member.check_password(NEW)


def test_changing_a_password_otherwise_asks_for_the_old_one(member_client, member):
    give_password(member, OLD)

    member_client.post(
        reverse("users:password_set"), {"new_password1": NEW, "new_password2": NEW}
    )

    member.refresh_from_db()
    assert not member.check_password(NEW)


def test_a_login_link_8_days_old_does_not_log_in(client, member):
    url = link_url(member)
    LoginLink.objects.update(created_at=timezone.now() - timedelta(days=8))

    response = client.post(url)

    assert response.status_code == 410
    assert logged_in_as(client) is None


def test_a_login_link_for_a_deactivated_member_does_not_log_in(client):
    gone = UserFactory(username="jonas", is_active=False)

    response = client.post(link_url(gone))

    assert response.status_code == 410
    assert logged_in_as(client) is None


def test_deactivating_a_member_drops_their_unused_login_links(staff_client, member):
    url = link_url(member)

    staff_client.post(reverse("users:member_deactivate", args=[member.pk]))
    staff_client.post(reverse("users:member_reactivate", args=[member.pk]))

    assert Client().post(url).status_code == 410


def test_an_unknown_login_link_is_refused(client, member):
    response = client.post(reverse("users:login_link", args=["nope"]))

    assert response.status_code == 410


def test_the_database_holds_no_raw_login_link_token(member):
    token = LoginLinkIssue.run(member)

    stored = [str(value) for value in LoginLink.objects.values().get().values()]
    assert not any(token in value for value in stored)


@pytest.mark.parametrize("target", ["other_admin", "self"])
def test_no_login_link_for_an_administrator(staff_client, staff, target):
    admin = (
        UserFactory(username="petras", is_staff=True)
        if target == "other_admin"
        else staff
    )

    response = staff_client.post(reverse("users:member_login_link", args=[admin.pk]))

    assert response.status_code == 404
    assert not LoginLink.objects.exists()


def test_promoting_a_member_drops_their_unused_login_link(staff_client, member):
    # the administrator who made it could log in as the new administrator
    url = link_url(member)
    visitor = Client()

    staff_client.post(reverse("users:member_promote", args=[member.pk]))

    assert visitor.post(url).status_code == 410
    assert logged_in_as(visitor) is None


def test_a_new_login_link_drops_the_older_one(client, member):
    old = link_url(member)
    link_url(member)

    assert client.post(old).status_code == 410


def test_any_login_drops_unused_login_links(client, member):
    login = give_password(member, "Kastonai-1958")
    url = link_url(member)

    client.login(**login)

    assert Client().post(url).status_code == 410


def test_setting_a_password_without_the_old_one_lasts_minutes(client, member):
    give_password(member, OLD)
    client.post(link_url(member))
    session = client.session
    session["sets_password"] = (timezone.now() - timedelta(minutes=31)).timestamp()
    session.save()

    client.post(
        reverse("users:password_set"), {"new_password1": NEW, "new_password2": NEW}
    )

    member.refresh_from_db()
    assert not member.check_password(NEW)


def test_a_reset_email_links_to_the_site_url(client, settings):
    settings.SITE_URL = "https://nuotraukos.example.lt"
    # a reset goes only to someone who has a password to forget
    give_password(UserFactory(username="ona", email="ona@example.com"), OLD)

    client.post(reverse("users:password_reset"), {"email": "ona@example.com"})

    assert "https://nuotraukos.example.lt/slaptazodis/naujas/" in mail.outbox[0].body


def test_no_login_link_for_a_deactivated_member(staff_client):
    gone = UserFactory(username="jonas", is_active=False)

    response = staff_client.post(reverse("users:member_login_link", args=[gone.pk]))

    assert response.status_code == 404


def test_a_new_login_link_has_a_copy_button(staff_client, member):
    response = staff_client.post(reverse("users:member_login_link", args=[member.pk]))

    page = response.content.decode()
    assert "data-copy-button" in page
    assert "Kopijuoti" in page
    assert "Nukopijuota" in page
    assert "Spauskite Ctrl+C" in page
    assert "js/copy_link.js" in page


def test_members_offers_a_login_link_only_for_members(staff_client, member):
    admin = UserFactory(username="petras", is_staff=True)

    page = staff_client.get(reverse("users:members")).content.decode()

    assert reverse("users:member_login_link", args=[member.pk]) in page
    assert reverse("users:member_login_link", args=[admin.pk]) not in page


def test_an_unknown_login_links_page_says_it_expired(client):
    response = client.get(reverse("users:login_link", args=["nope"]))

    assert response.status_code == 410
    assert "users/login_link_expired.html" in [t.name for t in response.templates]


@pytest.mark.parametrize(
    ("days", "said"),
    [(7, "7 dienas"), (10, "10 dienų"), (1, "1 dieną")],
)
def test_the_new_link_says_how_long_it_lasts(
    staff_client, member, settings, days, said
):
    settings.LOGIN_LINK_VALID_DAYS = days

    response = staff_client.post(reverse("users:member_login_link", args=[member.pk]))

    assert f"Ji veikia vieną kartą, {said}, ir rodoma tik dabar." in response.text
