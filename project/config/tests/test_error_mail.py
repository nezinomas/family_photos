import logging.config
import smtplib

import pytest
from django.core import mail
from django.core.exceptions import ImproperlyConfigured
from django.core.mail.backends.locmem import EmailBackend
from django.utils.log import configure_logging

from ..logs import administrators, logging_config

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.urls("project.config.tests.failing_urls"),
]


@pytest.fixture
def site_log(tmp_path, settings):
    # the server's own logging, as production.py sets it; the suite's afterwards
    logging.config.dictConfig(logging_config(str(tmp_path / "site.log")))
    settings.ADMINS = ["keeper@example.com"]
    yield tmp_path / "site.log"
    configure_logging(settings.LOGGING_CONFIG, settings.LOGGING)


@pytest.fixture
def server(member_client, site_log):
    # a member's browser on the server: an error answers with the site's 500 page
    member_client.raise_request_exception = False
    return member_client


def test_a_server_error_is_mailed_to_the_administrators(server, site_log):
    # relatives do not report a broken page: the administrator must hear of it
    response = server.get("/sugedo/")

    assert response.status_code == 500
    assert [letter.to for letter in mail.outbox] == [["keeper@example.com"]]
    assert "a bug in a view" in mail.outbox[0].body
    assert "a bug in a view" in site_log.read_text(encoding="utf-8")


def test_the_error_mail_holds_no_password_and_no_session(server):
    server.post("/sugedo/", {"password": "slaptas-zodis-123"})

    body = mail.outbox[0].body
    assert "slaptas-zodis-123" not in body
    assert server.cookies["sessionid"].value not in body


def test_a_refused_error_mail_still_answers_with_the_error_page(
    server, site_log, monkeypatch
):
    # a revoked app password must not turn every error into a hung worker
    def refuse(self, messages):
        raise smtplib.SMTPAuthenticationError(535, b"bad credentials")

    monkeypatch.setattr(EmailBackend, "send_messages", refuse)

    response = server.get("/sugedo/")

    assert response.status_code == 500
    assert "Kažkas nepavyko" in response.content.decode()
    assert "error mail not sent" in site_log.read_text(encoding="utf-8")


def test_a_stranger_host_is_logged_but_not_mailed(server, site_log):
    # every bot that knocks with another name must not fill the inbox
    response = server.get("/sugedo/", HTTP_HOST="kitas.example")

    assert response.status_code == 400
    assert mail.outbox == []
    assert "kitas.example" in site_log.read_text(encoding="utf-8")


@pytest.mark.parametrize("method", ["get", "post"])
def test_a_refused_request_is_logged_but_not_mailed(client, site_log, method):
    # a stranger can send these without end, and each one would be a mail
    fields = {f"f{number}": "" for number in range(1001)}

    response = getattr(client, method)("/prisijungti/", fields)

    assert response.status_code == 400
    assert mail.outbox == []
    assert "TooManyFieldsSent" in site_log.read_text(encoding="utf-8")


def test_the_administrators_come_from_conf():
    email = {"admins": ["keeper@example.com", "second@example.com"]}

    assert administrators(email) == ["keeper@example.com", "second@example.com"]


@pytest.mark.parametrize(
    "email",
    [{}, {"admins": []}, {"admins": "keeper@example.com"}, {"admins": ["keeper"]}],
    ids=["left out", "empty", "not a list", "not an address"],
)
def test_a_server_without_an_administrator_to_mail_does_not_start(email):
    # an error mail to nobody is the silence this mail is for
    with pytest.raises(ImproperlyConfigured, match=r"\[email\] admins"):
        administrators(email)
