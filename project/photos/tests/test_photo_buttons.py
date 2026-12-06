"""The buttons of the photo page and its edit page, laid out for older relatives:
labelled, full size, the way back alone at the top, the steps under the photo."""

import re

import pytest
from django.test import Client
from django.urls import reverse

from ..models import Tag
from .factories import CommentFactory, PersonFactory, PhotoFactory, TagFactory

pytestmark = pytest.mark.django_db


def get(client, url: str) -> str:
    return client.get(url).content.decode()


def photo_page(client, number=12) -> str:
    return get(client, reverse("photos:photo", args=[number]))


def test_the_photo_page_has_one_way_back_and_no_close_icon(member_client):
    PhotoFactory(number=12)

    content = photo_page(member_client)

    assert 'class="close"' not in content
    assert "Visos nuotraukos" not in content
    assert content.count('class="button button--quiet back"') == 1


def test_the_steps_sit_under_the_photo_at_full_size(member_client):
    for number in (3, 12, 20):
        PhotoFactory(number=number)

    content = photo_page(member_client)

    figure_ends = content.index("</figure>")
    assert content.index('rel="prev"') > figure_ends
    assert content.index('rel="next"') > figure_ends
    assert re.search(
        r'<a class="button button--quiet steps__previous" rel="prev"[^>]*>'
        r'<span aria-hidden="true">←</span> Ankstesnė</a>',
        content,
    )
    assert re.search(
        r'<a class="button button--quiet steps__next" rel="next"[^>]*>'
        r'Kita <span aria-hidden="true">→</span></a>',
        content,
    )


def test_a_photo_with_a_back_has_a_turn_over_button(member_client):
    PhotoFactory(number=12)

    content = photo_page(member_client)

    # hidden until flip.js runs: without it, the button would do nothing
    assert re.search(r"<button[^>]*data-flip-turn[^>]*hidden>", content)
    assert "Apversti — žiūrėti nugarėlę" in content
    assert "Rodyti priekį" in content
    assert "Paspauskite nuotrauką, kad pamatytumėte nugarėlę." in content


def test_a_photo_without_a_back_has_no_turn_over_button(member_client):
    PhotoFactory(number=12, back="", back_web="", back_thumb="")

    assert "data-flip-turn" not in photo_page(member_client)


def test_downloads_say_what_they_download_in_their_own_row(member_client):
    PhotoFactory(number=12)

    content = photo_page(member_client)

    downloads = re.search(r'<p class="photo__downloads">(.*?)</p>', content, re.S)
    assert downloads
    assert "Atsisiųsti priekį" in downloads.group(1)
    assert "Atsisiųsti nugarėlę" in downloads.group(1)
    assert "Originalas" not in content


def test_administrators_find_their_buttons_together(staff_client, member):
    PhotoFactory(number=12)
    member_client = Client()
    member_client.force_login(member)

    staff = photo_page(staff_client)
    member = photo_page(member_client)

    admin = re.search(
        r'<section class="photo__admin"[^>]*>(.*?)</section>', staff, re.S
    )
    assert admin
    assert "Administratoriams" in admin.group(1)
    assert reverse("photos:history", args=[12]) in admin.group(1)
    assert reverse("photos:photo_merge", args=[12]) in admin.group(1)
    assert "photo__admin" not in member


def test_comment_edit_and_delete_are_small_labelled_icons_delete_in_red(
    member_client, member
):
    CommentFactory(photo=PhotoFactory(number=12), author=member)

    content = photo_page(member_client)

    actions = re.search(r'<p class="comment__actions">(.*?)</p>', content, re.S)
    assert actions
    assert re.search(
        r'<a class="icon-button" href="[^"]*" aria-label="Redaguoti" '
        r'title="Redaguoti">\s*<svg[^>]*aria-hidden="true"',
        actions.group(1),
    )
    assert re.search(
        r'<a class="icon-button icon-button--danger" href="[^"]*" '
        r'aria-label="Ištrinti" title="Ištrinti">\s*<svg[^>]*aria-hidden="true"',
        actions.group(1),
    )
    assert "button--quiet" not in actions.group(1)


def test_removing_my_tag_asks_first(member_client, member):
    ona = PersonFactory(name="Ona")
    member.person = ona
    member.save()
    tag = TagFactory(photo=PhotoFactory(number=12), person=ona)
    confirm = reverse("photos:tag_remove", args=[tag.pk])

    content = photo_page(member_client)
    page = get(member_client, confirm)

    assert re.search(
        rf'<a class="button button--quiet" href="{confirm}">Pašalinti mano žymą</a>',
        content,
    )
    assert "Jūsų vardas bus nuimtas nuo nuotraukos 0012." in page
    assert Tag.objects.exists()


def test_the_confirmation_of_anothers_tag_answers_403(member_client, member):
    member.person = PersonFactory(name="Ona")
    member.save()
    tag = TagFactory(photo=PhotoFactory(number=12), person__name="Jonas")

    response = member_client.get(reverse("photos:tag_remove", args=[tag.pk]))

    assert response.status_code == 403


def test_the_edit_page_has_one_way_back_and_an_actions_row(member_client):
    PhotoFactory(number=12)

    content = get(member_client, reverse("photos:photo_edit", args=[12]))

    assert 'class="close"' not in content
    assert content.count('class="button button--quiet back"') == 1
    assert re.search(
        r'<p class="form-actions">\s*<button class="button" type="submit">Išsaugoti'
        r'</button>\s*<a class="button button--quiet" href="/nuotrauka/12/">Atšaukti',
        content,
    )


@pytest.mark.parametrize("view", ["comment_edit", "comment_delete"])
def test_the_comment_pages_have_the_same_way_back(member_client, member, view):
    comment = CommentFactory(photo=PhotoFactory(number=12), author=member)

    content = get(member_client, reverse(f"photos:{view}", args=[comment.pk]))

    assert 'class="close"' not in content
    assert content.count('class="button button--quiet back"') == 1
