"""The person rows on the photo edit form: one empty row, more added by a button."""

import re

import pytest
from django.urls import reverse

from .factories import PhotoFactory, TagFactory

pytestmark = pytest.mark.django_db


def edit_page(client, number) -> str:
    return client.get(reverse("photos:photo_edit", args=[number])).content.decode()


def test_an_untagged_photo_offers_one_empty_row(member_client):
    PhotoFactory(number=12)

    content = edit_page(member_client, 12)

    assert 'name="tags-0-name"' in content
    assert 'name="tags-1-name"' not in content
    assert re.search(r'name="tags-TOTAL_FORMS"[^>]*value="1"', content)


def test_tagged_people_come_before_one_empty_row(member_client):
    photo = PhotoFactory(number=12)
    TagFactory(photo=photo, person__name="Ona")
    TagFactory(photo=photo, person__name="Petras")

    content = edit_page(member_client, 12)

    assert re.search(r'name="tags-2-name"(?![^>]*value=)', content)
    assert 'name="tags-3-name"' not in content
    assert re.search(r'name="tags-TOTAL_FORMS"[^>]*value="3"', content)


def test_the_form_carries_a_blank_row_and_its_buttons(member_client):
    PhotoFactory(number=12)

    content = edit_page(member_client, 12)

    blank = re.search(r"<template data-tag-blank>(.*?)</template>", content, re.S)
    assert blank
    assert 'name="tags-__prefix__-name"' in blank.group(1)
    assert 'list="people"' in blank.group(1)
    assert re.search(
        r'<button class="button button--quiet tag-rows__add"[^>]*data-tag-add hidden>'
        r'<span aria-hidden="true">\+</span> Pridėti žmogų',
        content,
    )
    assert re.search(
        r'<button class="button button--quiet tag-rows__remove"[^>]*'
        r"data-tag-remove hidden>Išbraukti",
        content,
    )
    assert re.search(
        r'<script nonce="[^"]+" src="/static/js/tag_rows\.js"></script>', content
    )


def test_the_hint_is_short_and_where_gives_an_example(member_client):
    PhotoFactory(number=12)

    content = edit_page(member_client, 12)

    assert "Įrašykite, kas yra nuotraukoje" in content
    where = re.search(r'<input[^>]*name="tags-0-position_note"[^>]*>', content)
    assert 'placeholder="pvz., trečias iš kairės"' in where.group(0)


def test_a_removed_row_removes_its_tag(member_client):
    """The script drops a removed row and numbers the rest from 0 again."""
    photo = PhotoFactory(number=12)
    TagFactory(photo=photo, person__name="Ona")
    TagFactory(photo=photo, person__name="Petras", position_note="kairėje")

    member_client.post(
        reverse("photos:photo_edit", args=[12]),
        {
            "tags-TOTAL_FORMS": 2,
            "tags-INITIAL_FORMS": 2,
            "tags-0-name": "Petras",
            "tags-0-position_note": "kairėje",
            "tags-1-name": "",
            "tags-1-position_note": "",
            "tags_before": ["Ona", "Petras"],
        },
    )

    assert list(photo.tags.values_list("person__name", "position_note")) == [
        ("Petras", "kairėje")
    ]


def test_fewer_rows_than_tags_removes_the_missing_ones(member_client):
    """Removing a row with no blank row left sends fewer rows than there were tags."""
    photo = PhotoFactory(number=12)
    TagFactory(photo=photo, person__name="Ona")
    TagFactory(photo=photo, person__name="Petras")

    member_client.post(
        reverse("photos:photo_edit", args=[12]),
        {
            "tags-TOTAL_FORMS": 1,
            "tags-INITIAL_FORMS": 2,
            "tags-0-name": "Ona",
            "tags-0-position_note": "",
            "tags_before": ["Ona", "Petras"],
        },
    )

    assert list(photo.tags.values_list("person__name", flat=True)) == ["Ona"]
