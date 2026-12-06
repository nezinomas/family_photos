"""Who reaches each address: every URL name is listed here once, so a new one
cannot go live without someone deciding who may open it."""

import pytest
from django.urls import URLPattern, get_resolver, reverse

pytestmark = pytest.mark.django_db

# open without logging in: each takes a secret of its own or gives nothing away
PUBLIC = {
    "users:login",
    "users:password_reset",
    "users:password_reset_done",
    "users:password_reset_confirm",
    "users:login_link",
    "users:invite_signup",
}
MEMBERS = {
    "users:logout",
    "users:password_set",
    "users:profile",
    "users:digest",
    "photos:gallery",
    "photos:viewer",
    "photos:upload",
    "photos:photo",
    "photos:photo_edit",
    "photos:comment",
    "photos:comment_edit",
    "photos:comment_delete",
    "photos:tag_remove",
    "photos:person",
    "photos:person_me",
    "photos:media",
}
ADMINISTRATORS = {
    "users:invites",
    "users:invite_revoke",
    "users:members",
    "users:member_promote",
    "users:member_demote",
    "users:member_deactivate",
    "users:member_reactivate",
    "users:member_login_link",
    "photos:history",
    "photos:restore",
    "photos:photo_merge",
    "photos:person_merge",
    "photos:review",
    "photos:batch",
    "photos:batch_publish",
    "photos:photo_toggle",
}

# a value for each argument an address takes; none has to exist
ARGUMENTS = {
    "number": 1,
    "pk": 1,
    "token": "x",
    "uidb64": "x",
    "path": "photos/0001/front.jpg",
}


def addresses() -> dict[str, str]:
    """Every named URL of the site with its address, namespaced as reverse takes it."""
    found = {}
    for namespace, (_, resolver) in get_resolver().namespace_dict.items():
        for pattern in resolver.url_patterns:
            assert isinstance(pattern, URLPattern), "a nested include: walk it here"
            name = f"{namespace}:{pattern.name}"
            kwargs = {key: ARGUMENTS[key] for key in pattern.pattern.converters}
            found[name] = reverse(name, kwargs=kwargs)
    return found


def test_every_address_is_listed_once():
    listed = [*PUBLIC, *MEMBERS, *ADMINISTRATORS]

    assert sorted(listed) == sorted(addresses())


@pytest.mark.parametrize("method", ["get", "post"])
def test_a_visitor_is_sent_to_log_in(client, method):
    answers = {
        name: getattr(client, method)(url)
        for name, url in addresses().items()
        if name not in PUBLIC
    }

    assert {
        name
        for name, response in answers.items()
        if response.status_code != 302
        or not response.url.startswith(reverse("users:login"))
    } == set()


@pytest.mark.parametrize("method", ["get", "post"])
def test_a_member_is_refused_what_is_for_administrators(member_client, method):
    answers = {
        name: getattr(member_client, method)(url).status_code
        for name, url in addresses().items()
        if name in ADMINISTRATORS
    }

    assert answers == dict.fromkeys(ADMINISTRATORS, 403)
