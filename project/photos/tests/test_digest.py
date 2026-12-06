import smtplib
from datetime import datetime, timedelta, timezone

import pytest
from django.core import mail
from django.core.mail import EmailMessage
from django.core.management import CommandError, call_command

from ...users.models import User
from ...users.tests.factories import UserFactory
from .factories import CommentFactory, PhotoFactory, PlaceFactory

pytestmark = pytest.mark.django_db

LAST_WEEK = datetime.now(timezone.utc) - timedelta(days=7)
YESTERDAY = datetime.now(timezone.utc) - timedelta(days=1)


@pytest.fixture(autouse=True)
def site(settings):
    settings.SITE_URL = "https://photos.example.net/"


def reader(username="ona", **fields):
    defaults = {
        "email": f"{username}@example.com",
        "wants_digest": True,
        "digest_sent_at": LAST_WEEK,
    }
    return UserFactory(username=username, **{**defaults, **fields})


def new_photo(**fields):
    return PhotoFactory(**{"shown_at": YESTERDAY, **fields})


def test_an_opted_in_member_gets_new_photos_and_comments():
    member = reader()
    new_photo(number=12, year=1965, place=PlaceFactory(name="Kaunas"))
    CommentFactory(
        photo=PhotoFactory(number=3, shown_at=LAST_WEEK - timedelta(days=30)),
        author=UserFactory(username="jonas", first_name="Jonas"),
        text="Čia mūsų kiemas",
        created_at=YESTERDAY,
    )

    call_command("send_digest")

    [letter] = mail.outbox
    assert letter.to == [member.email]
    assert letter.subject == "Naujienos šeimos albume"
    assert "https://photos.example.net/nuotrauka/12/" in letter.body
    assert "1965 · Kaunas" in letter.body
    assert "Jonas" in letter.body
    assert "Čia mūsų kiemas" in letter.body
    assert "https://photos.example.net/nuotrauka/3/" in letter.body


@pytest.mark.parametrize(
    "fields",
    [{"wants_digest": False}, {"email": None}, {"is_active": False}],
    ids=["not opted in", "no email", "deactivated"],
)
def test_some_members_get_none(fields):
    reader(**fields)
    new_photo()

    call_command("send_digest")

    assert mail.outbox == []


def test_hidden_and_unpublished_photos_and_their_comments_are_left_out():
    reader()
    hidden = new_photo(number=41, hidden_at=YESTERDAY)
    waiting = PhotoFactory(number=42, published=False)
    CommentFactory(
        photo=hidden,
        author=UserFactory(username="jonas"),
        text="Paslėpta",
        created_at=YESTERDAY,
    )
    CommentFactory(
        photo=waiting,
        author=UserFactory(username="jonas"),
        text="Laukia",
        created_at=YESTERDAY,
    )
    new_photo(number=43)

    call_command("send_digest")

    [letter] = mail.outbox
    assert "/nuotrauka/43/" in letter.body
    assert "/nuotrauka/41/" not in letter.body
    assert "/nuotrauka/42/" not in letter.body
    assert "Paslėpta" not in letter.body
    assert "Laukia" not in letter.body


def test_a_members_own_comments_are_left_out():
    member = reader()
    CommentFactory(
        author=member,
        text="Mano pačios",
        photo=PhotoFactory(number=5),
        created_at=YESTERDAY,
    )

    call_command("send_digest")

    assert mail.outbox == []


def test_a_second_run_with_nothing_new_sends_nothing():
    reader()
    new_photo()
    call_command("send_digest")

    call_command("send_digest")

    assert len(mail.outbox) == 1


def test_news_before_the_last_digest_is_not_sent_again():
    reader(digest_sent_at=YESTERDAY + timedelta(hours=1))
    new_photo()

    call_command("send_digest")

    assert mail.outbox == []


def test_html_in_a_comment_is_sent_as_written():
    reader()
    CommentFactory(
        text='Tėtis & "Volga"',
        author=UserFactory(username="jonas"),
        created_at=YESTERDAY,
    )

    call_command("send_digest")

    assert 'Tėtis & "Volga"' in mail.outbox[0].body


def test_one_refused_address_does_not_stop_the_others(monkeypatch):
    reader("ona")
    reader("jonas")
    new_photo()
    send = EmailMessage.send

    def refuse_ona(letter, *args, **kwargs):
        if letter.to == ["ona@example.com"]:
            raise smtplib.SMTPRecipientsRefused({"ona@example.com": (550, b"no")})
        return send(letter, *args, **kwargs)

    monkeypatch.setattr(EmailMessage, "send", refuse_ona)

    with pytest.raises(CommandError, match=r"not sent: 1 \(ona\)"):
        call_command("send_digest")

    assert [letter.to for letter in mail.outbox] == [["jonas@example.com"]]
    assert User.objects.get(username="ona").digest_sent_at == LAST_WEEK


def test_a_mail_server_that_refuses_everyone_fails_the_run(monkeypatch, capsys):
    # cron mails only what reaches stderr or a non-zero exit: a revoked app
    # password must not pass as "Digests sent: 0"
    reader("ona")
    reader("jonas")
    new_photo()

    def refuse(letter, *args, **kwargs):
        raise smtplib.SMTPAuthenticationError(535, b"bad credentials")

    monkeypatch.setattr(EmailMessage, "send", refuse)

    with pytest.raises(CommandError, match=r"not sent: 2 \(ona, jonas\)"):
        call_command("send_digest")

    assert "Digests sent: 0" in capsys.readouterr().out
    assert mail.outbox == []


def test_news_from_the_last_minutes_waits_for_the_next_letter():
    reader()
    new_photo(number=7, shown_at=datetime.now(timezone.utc) - timedelta(minutes=1))

    call_command("send_digest")

    assert mail.outbox == []


def test_reads_do_not_grow_with_the_news(django_assert_num_queries):
    for name in ["a", "b", "c", "d"]:
        reader(name)
    for number in range(1, 7):
        CommentFactory(
            photo=new_photo(number=number),
            author=UserFactory(username="j"),
            created_at=YESTERDAY,
        )

    # members, photos, comments, then one save per letter sent
    with django_assert_num_queries(3 + 4):
        call_command("send_digest")

    assert len(mail.outbox) == 4
