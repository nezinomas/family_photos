import re

import pytest
from django.core import mail
from django.urls import reverse

from .factories import UserFactory

pytestmark = pytest.mark.django_db

NEW = "Naujas-Albumas-1960"


def test_login_page_links_to_password_reset(client):
    page = client.get(reverse("users:login")).content.decode()

    assert "Pamiršote slaptažodį?" in page
    assert reverse("users:password_reset") in page


def test_a_reset_email_carries_a_working_link(client):
    user = UserFactory(username="ona", email="ona@example.com")

    client.post(reverse("users:password_reset"), {"email": "ONA@example.com"})

    assert len(mail.outbox) == 1
    assert mail.outbox[0].to == ["ona@example.com"]
    url = re.search(r"https?://\S+", mail.outbox[0].body).group()
    form = client.get(url, follow=True)
    response = client.post(
        form.redirect_chain[-1][0], {"new_password1": NEW, "new_password2": NEW}
    )
    user.refresh_from_db()
    assert response.status_code == 302
    assert user.check_password(NEW)


def test_a_reset_for_an_unknown_email_sends_nothing(client):
    response = client.post(reverse("users:password_reset"), {"email": "x@example.com"})

    assert response.status_code == 302
    assert mail.outbox == []


def test_a_deactivated_member_gets_no_reset_email(client):
    UserFactory(username="ona", email="ona@example.com", is_active=False)

    client.post(reverse("users:password_reset"), {"email": "ona@example.com"})

    assert mail.outbox == []


def test_a_used_reset_link_says_it_expired(client):
    UserFactory(username="ona", email="ona@example.com")
    client.post(reverse("users:password_reset"), {"email": "ona@example.com"})
    url = re.search(r"https?://\S+", mail.outbox[0].body).group()
    form = client.get(url, follow=True)
    client.post(
        form.redirect_chain[-1][0], {"new_password1": NEW, "new_password2": NEW}
    )

    page = client.get(url, follow=True).content.decode()

    assert "Ši nuoroda nebegalioja." in page
