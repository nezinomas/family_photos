import pytest
from django.template.loader import render_to_string
from django.urls import reverse

pytestmark = pytest.mark.django_db


def test_a_missing_page_says_so_in_lithuanian(member_client):
    response = member_client.get(reverse("photos:photo", args=[4040]))

    assert response.status_code == 404
    assert "Puslapis nerastas" in response.content.decode()


def test_a_closed_page_says_so_in_lithuanian(member_client):
    response = member_client.get(reverse("users:members"))

    assert response.status_code == 403
    assert "Čia jums neleidžiama" in response.content.decode()


def test_the_server_error_page_renders_without_a_request():
    assert "Kažkas nepavyko" in render_to_string("500.html")
