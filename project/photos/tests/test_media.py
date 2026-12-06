from datetime import datetime, timezone

import pytest
from django.urls import reverse

from .factories import BatchFactory, PhotoFactory

pytestmark = pytest.mark.django_db


@pytest.fixture
def stored(media_root):
    def write(name: str) -> str:
        path = media_root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"jpeg")
        return name

    return write


def get(client, path):
    return client.get(reverse("photos:media", args=[path]))


def test_a_member_gets_a_published_photo(member_client, stored):
    PhotoFactory(number=1, front_web=stored("photos/0001/front_web.jpg"))

    response = get(member_client, "photos/0001/front_web.jpg")

    assert (response.status_code, b"".join(response.streaming_content)) == (
        200,
        b"jpeg",
    )
    assert response["Cache-Control"] == "private, max-age=86400"


@pytest.mark.parametrize(
    "path",
    [
        "photos/0002/front_web.jpg",
        "photos/0009/front_web.jpg",
        "batches/0001/front_preview.jpg",
        "photos/../photos/0001/front_web.jpg",
        "other/file.jpg",
        "photos/abc/front.jpg",
        # a digit int() cannot read
        "photos/²/front.jpg",
    ],
)
def test_a_member_gets_nothing_else(member_client, stored, path):
    PhotoFactory(number=1, front_web=stored("photos/0001/front_web.jpg"))
    PhotoFactory(
        number=2, published=False, front_web=stored("photos/0002/front_web.jpg")
    )
    BatchFactory(front_preview=stored("batches/0001/front_preview.jpg"))

    assert get(member_client, path).status_code == 404


def test_a_member_gets_no_file_of_a_hidden_photo(member_client, stored):
    PhotoFactory(
        number=1,
        hidden_at=datetime(2026, 12, 1, tzinfo=timezone.utc),
        front_web=stored("photos/0001/front_web.jpg"),
    )

    assert get(member_client, "photos/0001/front_web.jpg").status_code == 404


@pytest.mark.parametrize(
    "path", ["photos/0002/front_web.jpg", "batches/0001/front_preview.jpg"]
)
def test_staff_get_unpublished_files_and_previews(staff_client, stored, path):
    PhotoFactory(
        number=2, published=False, front_web=stored("photos/0002/front_web.jpg")
    )
    BatchFactory(front_preview=stored("batches/0001/front_preview.jpg"))

    assert get(staff_client, path).status_code == 200


def test_anonymous_gets_the_login_page(client, stored):
    PhotoFactory(number=1, front_web=stored("photos/0001/front_web.jpg"))

    response = get(client, "photos/0001/front_web.jpg")

    assert response["Location"].startswith("/prisijungti/?next=/media/photos/0001/")


@pytest.mark.parametrize(
    ("who", "path", "status"),
    [
        ("client", "photos/0001/front_web.jpg", 302),
        ("member_client", "photos/0002/front_web.jpg", 404),
    ],
)
def test_a_refusal_is_not_for_a_cdn_to_keep(request, stored, who, path, status):
    # Cloudflare keeps a .jpg address's redirect 20 minutes and its 404 three when
    # the answer says nothing, and would hand it to members in place of the image
    PhotoFactory(number=1, front_web=stored("photos/0001/front_web.jpg"))

    response = get(request.getfixturevalue(who), path)

    assert (response.status_code, response["Cache-Control"]) == (status, "private")


def test_production_hands_the_file_to_nginx(member_client, stored, settings):
    settings.MEDIA_ACCEL_PREFIX = "/protected-media/"
    PhotoFactory(number=1, front_web=stored("photos/0001/front_web.jpg"))

    response = get(member_client, "photos/0001/front_web.jpg")

    assert (response["X-Accel-Redirect"], response["Content-Type"]) == (
        "/protected-media/photos/0001/front_web.jpg",
        "image/jpeg",
    )
    assert response.content == b""


@pytest.mark.parametrize(
    ("who", "status"), [("member_client", 404), ("staff_client", 200)]
)
def test_a_previous_file_is_for_administrators_only(request, stored, who, status):
    PhotoFactory(number=1, front=stored("photos/0001/front.jpg"))
    stored("photos/0001/previous/20261206T093000-front.jpg")

    client = request.getfixturevalue(who)

    assert get(
        client, "photos/0001/previous/20261206T093000-front.jpg"
    ).status_code == (status)


@pytest.mark.parametrize(
    "path",
    [
        "photos/0001/PREVIOUS/20261206T093000-front.jpg",
        "photos/0001/previous\20261206T093000-front.jpg",
    ],
)
def test_a_previous_file_cannot_be_reached_another_way(member_client, stored, path):
    PhotoFactory(number=1, front=stored("photos/0001/front.jpg"))
    stored("photos/0001/previous/20261206T093000-front.jpg")

    assert get(member_client, path).status_code == 404


@pytest.mark.parametrize("side", ["front", "back"])
def test_a_full_size_side_downloads_as_a_file(member_client, stored, side):
    PhotoFactory(number=1, **{side: stored(f"photos/0001/{side}.jpg")})

    response = get(member_client, f"photos/0001/{side}.jpg")

    assert response["Content-Disposition"] == (
        f'attachment; filename="0001-{side}.jpg"'
    )
    assert b"".join(response.streaming_content) == b"jpeg"


def test_a_copy_for_the_screen_shows_in_the_page(member_client, stored):
    PhotoFactory(number=1, front_web=stored("photos/0001/front_web.jpg"))

    response = get(member_client, "photos/0001/front_web.jpg")

    assert "attachment" not in response.get("Content-Disposition", "")


def test_nginx_hands_a_download_over_as_a_file(member_client, stored, settings):
    settings.MEDIA_ACCEL_PREFIX = "/protected-media/"
    PhotoFactory(number=1, front=stored("photos/0001/front.jpg"))

    response = get(member_client, "photos/0001/front.jpg")

    assert response["Content-Disposition"] == 'attachment; filename="0001-front.jpg"'


def test_a_browser_keeps_a_file_as_long_as_the_settings_say(
    member_client, stored, settings
):
    settings.MEDIA_MAX_AGE = 60
    PhotoFactory(number=1, front_web=stored("photos/0001/front_web.jpg"))

    response = get(member_client, "photos/0001/front_web.jpg")

    assert response["Cache-Control"] == "private, max-age=60"
