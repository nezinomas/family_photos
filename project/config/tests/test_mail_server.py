import pytest

from ..mail import mail_server

LOGIN = {"host": "smtp.example.com", "user": "keeper", "password": "secret"}
LOCAL = {"host": "127.0.0.1", "port": 25}


@pytest.mark.parametrize(
    ("port", "ssl", "tls"),
    [(465, True, False), (587, False, True), (25, False, True)],
)
def test_a_login_never_travels_without_tls(port, ssl, tls):
    options = mail_server(LOGIN | {"port": port})

    assert (options["use_ssl"], options["use_tls"]) == (ssl, tls)
    assert (options["username"], options["password"]) == ("keeper", "secret")


@pytest.mark.parametrize(
    "email",
    [LOCAL, LOCAL | {"user": "", "password": ""}],
    ids=["left out", "empty"],
)
def test_the_machines_own_mail_server_needs_no_login_and_no_tls(email):
    options = mail_server(email)

    assert (options["host"], options["port"]) == ("127.0.0.1", 25)
    assert (options["username"], options["password"]) == ("", "")
    assert (options["use_ssl"], options["use_tls"]) == (False, False)
