import re
from datetime import datetime, timezone

import pytest
from django.urls import reverse

from ..services.digest_choice import DigestChoice

pytestmark = pytest.mark.django_db

LONG_AGO = datetime(2020, 1, 1, tzinfo=timezone.utc)
OPTED_IN_AT = datetime(2026, 12, 1, 9, 30, tzinfo=timezone.utc)


@pytest.fixture
def member(member):
    member.email = "ona@example.com"
    member.digest_sent_at = LONG_AGO
    member.save()
    return member


def test_profile_offers_the_weekly_letter_off(member_client):
    page = member_client.get(reverse("users:profile")).content.decode()

    assert "Savaitės naujienos el. paštu" in page
    assert "Siųsti man laišką" in page
    box = re.search(r'<input type="checkbox" name="wants_digest"[^>]*>', page)
    assert " checked" not in box.group()


def test_without_an_email_the_profile_asks_for_one(member_client, member):
    member.email = None
    member.save()

    page = member_client.get(reverse("users:profile")).content.decode()

    assert "Kad gautumėte laišką, viršuje įrašykite el. pašto adresą." in page
    assert "Siųsti man laišką" not in page


def test_without_an_email_one_cannot_opt_in(member_client, member):
    member.email = None
    member.save()

    member_client.post(reverse("users:digest"), {"wants_digest": "on"})

    member.refresh_from_db()
    assert not member.wants_digest


def test_a_member_opts_in_without_a_password(member_client, member):
    response = member_client.post(reverse("users:digest"), {"wants_digest": "on"})

    member.refresh_from_db()
    assert response.status_code == 302
    assert member.wants_digest


def test_opting_in_starts_the_news_from_the_time_given(member):
    DigestChoice.run(member, True, OPTED_IN_AT)

    member.refresh_from_db()
    assert (member.wants_digest, member.digest_sent_at) == (True, OPTED_IN_AT)


def test_opting_in_on_the_profile_starts_the_news_from_now(member_client, member):
    member_client.post(reverse("users:digest"), {"wants_digest": "on"})

    member.refresh_from_db()
    assert member.digest_sent_at > LONG_AGO


def test_saving_while_opted_in_keeps_the_last_letter_time(member_client, member):
    member.wants_digest = True
    member.save()

    member_client.post(reverse("users:digest"), {"wants_digest": "on"})

    member.refresh_from_db()
    assert member.digest_sent_at == LONG_AGO


def test_a_member_opts_out(member_client, member):
    member.wants_digest = True
    member.save()

    member_client.post(reverse("users:digest"), {})

    member.refresh_from_db()
    assert not member.wants_digest
    assert member.digest_sent_at == LONG_AGO
