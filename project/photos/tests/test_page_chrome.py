import re

import pytest
from django.urls import reverse

from .factories import PersonFactory, PhotoFactory

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize(
    ("url", "label"),
    [
        ("users:invites", "Pakvietimai"),
        ("users:members", "Nariai"),
        ("photos:review", "Peržiūra"),
    ],
)
def test_the_header_marks_the_page_you_are_on(staff_client, url, label):
    content = staff_client.get(reverse(url)).content.decode()

    assert re.search(rf'aria-current="page">{label}</a>', content)
    assert content.count('aria-current="page"') == 1


@pytest.mark.parametrize(
    ("name", "label"),
    [("person", "Visos nuotraukos"), ("history", "Atgal"), ("merge", "Atgal")],
)
def test_every_page_goes_back_with_the_same_button(staff_client, name, label):
    photo = PhotoFactory(number=1)
    person = PersonFactory(name="Ona")
    url = {
        "person": reverse("photos:person", args=[person.pk]),
        "history": reverse("photos:history", args=[photo.number]),
        "merge": reverse("photos:photo_merge", args=[photo.number]),
    }[name]

    content = staff_client.get(url).content.decode()

    assert re.search(
        r'<p class="page-back"><a class="button button--quiet back" href="[^"]+">'
        rf'<span aria-hidden="true">←</span> {label}</a></p>',
        content,
    )
