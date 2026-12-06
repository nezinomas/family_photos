import math
from dataclasses import dataclass

from django.conf import settings
from django.core.paginator import Paginator
from django.db.models import Count, Q, QuerySet
from django.http import QueryDict
from django.urls import reverse
from django.utils.translation import gettext as _

from ...users.models import User
from ..forms import NEWEST, SEARCH_LENGTH, UNDATED, GalleryFilterForm, clean_name
from ..models import Collection, Comment, Person, Photo, Tag
from ..numbers import is_number
from .model_services import (
    TILE_FIELDS,
    VIEWER_FIELDS,
    PhotoModelService,
    order,
)

# the query parameter naming the photo open in the full-screen viewer
VIEWER_SHOWS = "rodyti"
# the steps of the collections' and people's type, by their photo count
CLOUD_SIZES = 4
START = object()


class NothingToAppendError(Exception):
    """The next page asked for is gone: photos were hidden since the page before."""


@dataclass
class GalleryList:
    """The photos the gallery lists for a query: only those the member may see,
    filtered and searched, in the chosen order. The gallery and the viewer both
    read them here, so neither lists a photo the other would not."""

    visible: QuerySet
    filters: GalleryFilterForm
    ordered: QuerySet
    newest: bool
    # the people, places and collections on the visible photos
    named: dict[str, QuerySet]

    @classmethod
    def load(cls, user: User, query: QueryDict) -> "GalleryList":
        photos = PhotoModelService(user)
        visible = photos.objects
        filters = GalleryFilterForm(query)
        newest = query.get("tvarka") == NEWEST
        ordered = filtered(visible, filters).order_by(*order(newest))
        return cls(visible, filters, ordered, newest, photos.named())


@dataclass
class GalleryPage:
    """One page of tiles, or with ?iki=N the pages loaded so far; for an htmx
    request (`fragment`) only the tiles to append."""

    context: dict
    # all pages loaded so far: the address an append leaves in the browser
    here: str

    @classmethod
    def load(
        cls, user: User, query: QueryDict, path: str, fragment: bool
    ) -> "GalleryPage":
        listed = GalleryList.load(user, query)
        photos = listed.ordered.select_related("place").only(*TILE_FIELDS)
        paginator = Paginator(photos, settings.GALLERY_PAGE_SIZE)
        loaded = _number(query.get("iki"))
        asked = _number(query.get("page"))
        if fragment and asked > paginator.num_pages:
            raise NothingToAppendError
        last = paginator.get_page(loaded or asked or 1)
        first = last.number
        if loaded:
            first = max(1, first - settings.GALLERY_MAX_PAGES + 1)
        start = (first - 1) * settings.GALLERY_PAGE_SIZE
        tiles = list(photos[start : last.end_index()])
        # appended tiles continue the decade the page before ended in; a whole page
        # opens with its heading
        before = START
        if fragment and start:
            before = listed.ordered.values_list("year", flat=True)[start - 1]
        _mark_decades(tiles, before)

        links = query.copy()
        # the photo open in the viewer is the viewer's, not part of the gallery's links
        links.pop(VIEWER_SHOWS, None)
        this_page = f"{path}?{links.urlencode()}" if links else path
        links.pop("page", None)
        links.pop("iki", None)
        replace = links.copy()
        replace["iki"] = last.number
        here = f"{reverse('photos:gallery')}?{replace.urlencode()}"
        context = {
            "tiles": tiles,
            "count": paginator.count,
            "more": _with_page(links, last.next_page_number())
            if last.has_next()
            else "",
            "earlier": _with_page(links, first - 1) if first > 1 else "",
            "undated_count": listed.ordered.filter(year__isnull=True).count(),
            "eager_tiles": 0 if fragment else settings.GALLERY_EAGER_TILES,
            "page_size": settings.GALLERY_PAGE_SIZE,
            "order_query": f"tvarka={NEWEST}&" if listed.newest else "",
            # back from a photo opened from appended tiles lands on all pages so far
            "return_to": here if fragment else this_page,
        }
        if not fragment:
            context |= _whole_page(listed, path, links)
        return cls(context, here)


def _whole_page(listed: GalleryList, path: str, query: QueryDict) -> dict:
    """What a whole page shows around the tiles: the filters, the decade strip,
    the order toggle and the names beside the prints."""
    visible, filters, newest = listed.visible, listed.filters, listed.newest
    decades = _decades(visible)
    # an invalid form filters nothing, so no decade is current
    valid = filters.is_valid()
    decade = filters.cleaned_data["decade"] if valid else ""
    toggle = query.copy()
    if newest:
        toggle.pop("tvarka")
    else:
        toggle["tvarka"] = NEWEST
    return {
        "filters": filters,
        "newest": newest,
        "order_toggle": toggle.urlencode(),
        "decades": decades,
        "decade_links": _decade_links(path, query, decades, decade),
        **_browse(path, query, visible),
        # a filter not shown in its own list (the decades, the names): a
        # phone keeps the form open
        "filters_in_use": valid
        and any(filters.cleaned_data[key] for key in ("place", "paieska", "uzrasas")),
        "undated": UNDATED,
        **listed.named,
        # a submitted form sends its empty fields too: only a value filters
        "filtered": any(value for key, value in query.items() if key != "tvarka"),
        "order_only": f"tvarka={NEWEST}" if newest else "",
    }


@dataclass
class ViewerPhotos:
    """Every photo of the gallery's current filter, in its order, for the
    full-screen viewer; the page number is ignored."""

    entries: list[dict]

    @classmethod
    def load(cls, user: User, query: QueryDict) -> "ViewerPhotos":
        listed = GalleryList.load(user, query)
        photos = listed.ordered.select_related("place").only(*VIEWER_FIELDS)
        page_query = f"?tvarka={NEWEST}" if listed.newest else ""
        return cls([_viewer_entry(photo, page_query) for photo in photos])


def _viewer_entry(photo: Photo, page_query: str) -> dict:
    entry = {
        "number": photo.label,
        "label": photo.caption,
        "front": photo.cover_web.url,
        "page": reverse("photos:photo", args=[photo.number]) + page_query,
    }
    if photo.flips:
        entry["back"] = photo.back_web.url
    return entry


def _number(value: str | None) -> int:
    """A page number from the query; 0 when there is none."""
    try:
        return max(0, int(value or 0))
    except ValueError:
        return 0


def _with_page(query, number: int) -> str:
    return "&".join(part for part in (query.urlencode(), f"page={number}") if part)


def _mark_decades(tiles: list[Photo], before) -> None:
    """Mark the tiles that open a decade (or the undated group): a heading goes
    before them. `before` is the year of the tile before the first, or START."""
    previous = START if before is START else _decade(before)
    for photo in tiles:
        decade = _decade(photo.year)
        photo.opens_decade = decade != previous
        previous = decade


def _decade(year: int | None) -> int | None:
    return None if year is None else year // 10 * 10


def _decade_links(path, query, decades, current) -> list[dict]:
    """The decade strip: All, each decade, Undated, each a link that keeps the
    other filters and the order and starts again from the first page."""
    others = _without(query, "decade")

    def link(value):
        chosen = others.copy()
        if value:
            chosen["decade"] = value
        return f"{path}?{chosen.urlencode()}"

    # named as the period select names them: "1930-ieji", not the year 1930
    choices = [("", _("All"))]
    choices += [(str(d), _("%(decade)ss") % {"decade": d}) for d in decades]
    choices.append((UNDATED, _("Undated")))
    return [
        {"label": label, "href": link(value).rstrip("?"), "current": value == current}
        for value, label in choices
    ]


def _without(query, key):
    """The query without this filter and without empty values."""
    others = query.copy()
    others.pop(key, None)
    for name, values in list(others.lists()):
        others.setlist(name, [value for value in values if value])
    return others


def _browse(path, query, visible) -> dict:
    """The collections and people beside the prints: each links to its photos,
    keeping the other filters and counted within them; the chosen one links back
    to all. The most photographed people come first; everyone, by name, folds."""

    def chips(model, key):
        others = _without(query, key)
        within = filtered(visible, GalleryFilterForm(others))
        current = query.get(key, "")
        listed = Q(photos__in=within.values("pk"))
        # the chosen one stays, with 0, so it can still be cleared
        shown = listed | Q(pk=current) if is_number(current) else listed
        items = list(
            model.objects.filter(shown)
            .annotate(count=Count("photos", filter=listed, distinct=True))
            .order_by("name")
        )
        most = max((item.count for item in items), default=0)
        for item in items:
            item.size = _cloud_size(item.count, most)
            chosen = others.copy()
            item.current = str(item.pk) == current
            if not item.current:
                chosen[key] = item.pk
            item.href = f"{path}?{chosen.urlencode()}".rstrip("?")
        return items

    people = chips(Person, "person")
    by_count = sorted(people, key=lambda person: -person.count)
    top = by_count[: settings.GALLERY_TOP_PEOPLE]
    return {
        "browse_collections": chips(Collection, "rinkinys"),
        "browse_top_people": top,
        "browse_everyone": people if len(people) > len(top) else [],
        # a phone keeps the fold open while one is chosen, so it shows
        "browse_open": any(query.get(key) for key in ("person", "rinkinys")),
    }


def _cloud_size(count: int, most: int) -> int:
    """1 to CLOUD_SIZES: the more photos, the larger the name, on a log scale so a
    few large families do not leave everyone else the smallest."""
    if count <= 1 or most <= 1:
        return 1
    return 1 + round((CLOUD_SIZES - 1) * math.log(count) / math.log(most))


def _decades(photos) -> list[int]:
    years = photos.exclude(year__isnull=True).values_list("year", flat=True)
    return sorted({year // 10 * 10 for year in years})


def filtered(photos: QuerySet, filters: GalleryFilterForm) -> QuerySet:
    """The photos the gallery's filters and search leave; all when the filters
    are not valid."""
    if not filters.is_valid():
        return photos

    data = filters.cleaned_data
    if data["decade"] == UNDATED:
        photos = photos.filter(year__isnull=True)
    elif data["decade"]:
        start = int(data["decade"])
        photos = photos.filter(year__gte=start, year__lt=start + 10)
    if data["person"]:
        photos = photos.filter(people=data["person"])
    if data["place"]:
        photos = photos.filter(place=data["place"])
    if data["rinkinys"]:
        photos = photos.filter(collections=data["rinkinys"])
    if data["uzrasas"]:
        photos = photos.exclude(back_thumb="")
    # no name is longer than a place's; a longer search is cut, not refused
    if words := clean_name(data["paieska"])[:SEARCH_LENGTH]:
        # subqueries, so a photo with two matching people or comments is
        # listed once
        people = Tag.objects.filter(person__name__icontains=words)
        comments = Comment.objects.filter(text__icontains=words)
        collections = Photo.collections.through.objects.filter(
            collection__name__icontains=words
        )
        photos = photos.filter(
            Q(place__name__icontains=words)
            | Q(description__icontains=words)
            | Q(pk__in=people.values("photo"))
            | Q(pk__in=comments.values("photo"))
            | Q(pk__in=collections.values("photo"))
        )
    return photos
