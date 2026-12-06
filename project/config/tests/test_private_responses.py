import pytest
from django.urls import reverse

pytestmark = pytest.mark.django_db


def test_a_page_is_marked_private(member_client):
    assert member_client.get(reverse("photos:gallery"))["Cache-Control"] == "private"


def test_an_unknown_address_is_marked_private(member_client):
    response = member_client.get("/nera/tokio.jpg")

    assert (response.status_code, response["Cache-Control"]) == (404, "private")


def test_a_view_that_sets_its_own_keeps_it(member_client):
    response = member_client.get(reverse("photos:viewer"))

    assert response["Cache-Control"] == "private, no-store"
