"""The site's scripts, run in Chrome against a live server."""

import re
from collections.abc import Iterator

import pytest
from django.test import Client
from django.urls import reverse
from PIL import Image
from playwright.sync_api import Browser, Page, Route, sync_playwright

from ...users.tests.factories import InviteFactory, UserFactory
from ..models import Photo
from .factories import PhotoFactory

pytestmark = pytest.mark.django_db(transaction=True)

PHONE = {"width": 375, "height": 812}
WIDE = {"width": 1280, "height": 800}


@pytest.fixture(scope="module")
def browser() -> Iterator[Browser]:
    with pytest.MonkeyPatch.context() as patch, sync_playwright() as playwright:
        # Playwright's sync API keeps an event loop running in this thread, and
        # Django refuses the ORM beside one unless told it is not its own (its
        # documented switch for this case); set for as long as the loop runs
        patch.setenv("DJANGO_ALLOW_ASYNC_UNSAFE", "true")
        browser = playwright.chromium.launch(channel="chrome")
        yield browser
        browser.close()


def logged_in(browser: Browser, live_server, staff: bool = False, **options) -> Page:
    user = UserFactory(username="admin" if staff else "ona", is_staff=staff)
    client = Client()
    client.force_login(user)
    context = browser.new_context(base_url=live_server.url, **options)
    context.add_cookies(
        [
            {
                "name": "sessionid",
                "value": client.cookies["sessionid"].value,
                "url": live_server.url,
            }
        ]
    )
    return context.new_page()


def with_copies(photo: Photo, media_root) -> Photo:
    """The photo's web copies on disk, for the viewer to show."""
    for name in (photo.front_web.name, photo.back_web.name):
        path = media_root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (60, 40), "gray").save(path)
    return photo


# the viewer


def test_the_viewer_names_its_photo_as_the_tile_does(browser, live_server, media_root):
    with_copies(PhotoFactory(number=1, year=1932), media_root)
    page = logged_in(browser, live_server)
    page.goto(reverse("photos:gallery"))

    page.locator(".viewer-corner").first.click()
    image = page.locator(".viewer__image")
    image.wait_for()

    assert image.get_attribute("alt") == "Nuotrauka 0001"


def test_a_list_that_did_not_come_is_said_and_asked_for_again(
    browser, live_server, media_root
):
    with_copies(PhotoFactory(number=1), media_root)
    page = logged_in(browser, live_server)
    page.goto(reverse("photos:gallery"))
    asked = []

    def first_fails(route: Route) -> None:
        asked.append(route.request.url)
        if len(asked) == 1:
            route.fulfill(status=500, body="")
        else:
            route.continue_()

    page.route(re.compile(re.escape(reverse("photos:viewer"))), first_fails)
    missing = page.locator(".viewer__missing")

    page.locator(".viewer-corner").first.click()
    missing.wait_for(state="visible", timeout=2000)
    failed = missing.inner_text()
    page.locator("[data-viewer-close]").click()
    page.locator(".viewer-corner").first.click()
    page.locator(".viewer__image").wait_for()

    assert failed == (
        "Nuotraukų nepavyko įkelti. Patikrinkite ryšį ir bandykite dar kartą."
    )
    assert len(asked) == 2
    assert missing.is_hidden()
    assert page.locator("[data-viewer-page]").is_visible()


# the gallery's filters on a phone


def test_the_filters_button_says_whether_the_form_shows_as_the_width_changes(
    browser, live_server
):
    PhotoFactory(number=1)
    page = logged_in(browser, live_server, viewport=PHONE)
    page.goto(reverse("photos:gallery"))
    toggle = page.locator(".filters-toggle")
    folded = toggle.get_attribute("aria-expanded")

    page.set_viewport_size(WIDE)
    page.wait_for_function(
        "document.querySelector('.filters-toggle').ariaExpanded === 'true'",
        timeout=2000,
    )

    assert folded == "false"


def test_on_a_phone_the_chosen_decade_is_scrolled_into_the_strip(browser, live_server):
    for year in range(1900, 2030, 10):
        PhotoFactory(year=year)
    page = logged_in(browser, live_server, viewport=PHONE)

    page.goto(reverse("photos:gallery") + "?decade=2010")

    assert page.locator(".decades").evaluate("strip => strip.scrollLeft") > 0


def test_on_a_wide_screen_the_decades_are_not_scrolled(browser, live_server):
    for year in range(1900, 2030, 10):
        PhotoFactory(year=year)
    page = logged_in(browser, live_server, viewport=WIDE)

    page.goto(reverse("photos:gallery") + "?decade=2010")

    assert page.locator(".decades").evaluate("strip => strip.scrollLeft") == 0


# copying a link


def test_the_copy_button_says_it_copied_then_reads_as_before(browser, live_server):
    InviteFactory(name="Teta Birutė")
    page = logged_in(
        browser,
        live_server,
        staff=True,
        permissions=["clipboard-read", "clipboard-write"],
    )
    page.clock.install()
    page.goto(reverse("users:invites"))
    button = page.locator("[data-copy-button]")

    button.click()
    # the clipboard answers a moment later; the clock here keeps running too
    said = button.filter(has_text="Nukopijuota").inner_text(timeout=2000)
    page.clock.run_for(2000)
    still = button.inner_text()
    page.clock.run_for(600)

    assert (said, still, button.inner_text()) == (
        "Nukopijuota",
        "Nukopijuota",
        "Kopijuoti",
    )
