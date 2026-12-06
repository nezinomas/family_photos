"""Where a photo page leads back to, and the query that carries the order and
that return on to the next page."""

from django.http import HttpRequest
from django.utils.http import url_has_allowed_host_and_scheme, urlencode

from .forms import NEWEST
from .models import Photo


def return_to(request: HttpRequest) -> str:
    """The page a photo was opened from, passed as ?next=; only a page of this site."""
    target = request.GET.get("next", "")
    if target.startswith("/") and url_has_allowed_host_and_scheme(
        target, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    ):
        return target
    return ""


def keep(request: HttpRequest) -> str:
    """The query that carries the order and the return on to the next photo page."""
    query = {"tvarka": NEWEST} if request.GET.get("tvarka") == NEWEST else {}
    if target := return_to(request):
        query["next"] = target
    return "?" + urlencode(query) if query else ""


def keep_toward(request: HttpRequest, photo: Photo | None, newest: bool) -> str:
    """The query for a neighbour: the order, and the return to the same page,
    landing on the neighbour's tile."""
    query = {"tvarka": NEWEST} if newest else {}
    target = return_to(request)
    if target and photo is not None:
        page = target.partition("#")[0]
        query["next"] = f"{page}#nuotrauka-{photo.number}"
    return "?" + urlencode(query) if query else ""
