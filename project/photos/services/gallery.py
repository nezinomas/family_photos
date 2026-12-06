import math
from dataclasses import dataclass

from django.conf import settings
from django.core.paginator import Page, Paginator
from django.db.models import Count, Model, Q, QuerySet
from django.http import QueryDict
from django.urls import reverse
from django.utils.http import urlencode
from django.utils.translation import gettext as _

from ...users.models import User
from ..forms import GalleryFilterForm
from ..models import Collection, Comment, Person, Photo, Tag, decade_of, tidy_name
from ..numbers import is_number
from ..query import (
    COLLECTION,
    DECADE,
    LOADED,
    NEWEST,
    ORDER,
    PAGE,
    PERSON,
    PLACE,
    SEARCH,
    SEARCH_LENGTH,
    UNDATED,
    VIEWER,
    WRITING,
)
from .model_services import (
    TILE_FIELDS,
    VIEWER_FIELDS,
    PhotoModelService,
    order,
)

# the steps of the collections' and people's type, by their photo count
CLOUD_SIZES = 4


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
        newest = query.get(ORDER) == NEWEST
        ordered = filtered(visible, filters).order_by(*order(newest))
        return cls(visible, filters, ordered, newest, photos.named())


@dataclass
class Tile:
    photo: Photo
    # a heading goes before it: it opens a decade, or the undated group
    opens_decade: bool


@dataclass
class Pages:
    """The pages a request shows: one, or with ?iki=N those loaded so far, at most
    GALLERY_MAX_PAGES of them."""

    paginator: Paginator
    first: int
    last: Page

    @classmethod
    def of(cls, photos: QuerySet, query: QueryDict, fragment: bool) -> "Pages":
        paginator = Paginator(photos, settings.GALLERY_PAGE_SIZE)
        loaded = _number(query.get(LOADED, ""))
        asked = _number(query.get(PAGE, ""))
        if fragment and asked > paginator.num_pages:
            raise NothingToAppendError
        last = paginator.get_page(loaded or asked or 1)
        first = last.number
        if loaded:
            first = max(1, first - settings.GALLERY_MAX_PAGES + 1)
        return cls(paginator, first, last)

    @property
    def start(self) -> int:
        """The index of the first photo shown."""
        return (self.first - 1) * settings.GALLERY_PAGE_SIZE

    def photos(self) -> list[Photo]:
        return list(self.paginator.object_list[self.start : self.last.end_index()])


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
        pages = Pages.of(
            listed.ordered.select_related("place").only(*TILE_FIELDS), query, fragment
        )
        # appended tiles continue the decade the page before ended in; a whole page
        # opens with its heading
        before = ""
        if fragment and pages.start:
            before = listed.ordered.only("year")[pages.start - 1].decade_label

        # the photo open in the viewer is the viewer's, not part of the gallery's links
        shown = _without(query, VIEWER, keep_empty=True)
        links = _without(shown, PAGE, LOADED, keep_empty=True)
        here = _address(reverse("photos:gallery"), links, {LOADED: pages.last.number})
        context = {
            "tiles": _tiles(pages.photos(), before),
            "count": pages.paginator.count,
            "more": _with_page(links, pages.last.next_page_number())
            if pages.last.has_next()
            else "",
            "earlier": _with_page(links, pages.first - 1) if pages.first > 1 else "",
            "undated_count": listed.ordered.filter(year__isnull=True).count(),
            "eager_tiles": 0 if fragment else settings.GALLERY_EAGER_TILES,
            "page_size": settings.GALLERY_PAGE_SIZE,
            "order_query": f"{ORDER}={NEWEST}&" if listed.newest else "",
            # back from a photo opened from appended tiles lands on all pages so far
            "return_to": here if fragment else _address(path, shown, {}),
        }
        if not fragment:
            context |= _whole_page(listed, path, links)
        return cls(context, here)


def _whole_page(listed: GalleryList, path: str, query: QueryDict) -> dict:
    """What a whole page shows around the tiles: the filters, the decade strip,
    the order toggle and the names beside the prints."""
    filters, newest = listed.filters, listed.newest
    # an invalid form filters nothing, so no decade is current
    valid = filters.is_valid()
    chosen = filters.cleaned_data if valid else {}
    toggle = query.copy()
    if newest:
        toggle.pop(ORDER)
    else:
        toggle[ORDER] = NEWEST
    return {
        "filters": filters,
        "search_length": SEARCH_LENGTH,
        "newest": newest,
        "order_toggle": toggle.urlencode(),
        "decade_links": _decade_links(
            path, query, _decades(listed.visible), chosen.get(DECADE, "")
        ),
        **_browse(path, query, listed.visible),
        # a filter not shown in its own list (the decades, the names): a
        # phone keeps the form open
        "filters_in_use": any(chosen.get(key) for key in (PLACE, SEARCH, WRITING)),
        **listed.named,
        # a submitted form sends its empty fields too: only a value filters
        "filtered": any(value for key, value in query.items() if key != ORDER),
        "order_only": f"{ORDER}={NEWEST}" if newest else "",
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
        page_query = "?" + urlencode({ORDER: NEWEST}) if listed.newest else ""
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


def _number(value: str) -> int:
    """A page number from the query; 0 when there is none."""
    return int(value) if is_number(value) else 0


def _address(path: str, query: QueryDict, extra: dict) -> str:
    """The path with the query and the extra keys, each in place of any value the
    query had for it; no "?" when both are empty."""
    whole = query.copy()
    for key, value in extra.items():
        whole[key] = value
    return f"{path}?{whole.urlencode()}" if whole else path


def _with_page(query: QueryDict, number: int) -> str:
    return "&".join(part for part in (query.urlencode(), f"{PAGE}={number}") if part)


def _tiles(photos: list[Photo], before: str) -> list[Tile]:
    """The tiles, those that open a decade (or the undated group) marked;
    `before` is the decade of the tile before the first, "" when there is none."""
    tiles = []
    for photo in photos:
        tiles.append(Tile(photo, opens_decade=photo.decade_label != before))
        before = photo.decade_label
    return tiles


def _decade_links(
    path: str, query: QueryDict, decades: list[int], current: str
) -> list[dict]:
    """The decade strip and select: All, each decade, Undated, each a link that
    keeps the other filters and the order and starts again from the first page."""
    others = _without(query, DECADE)
    # named as the period select names them: "1930-ieji", not the year 1930
    choices = [("", _("All"))]
    choices += [(str(d), _("%(decade)ss") % {"decade": d}) for d in decades]
    choices.append((UNDATED, _("Undated")))
    return [
        {
            "value": value,
            "label": label,
            "href": _address(path, others, {DECADE: value} if value else {}),
            "current": value == current,
        }
        for value, label in choices
    ]


def _without(query: QueryDict, *keys: str, keep_empty: bool = False) -> QueryDict:
    """The query without these keys and, unless kept, without empty values."""
    others = query.copy()
    for key in keys:
        others.pop(key, None)
    if not keep_empty:
        for name, values in list(others.lists()):
            others.setlist(name, [value for value in values if value])
    return others


@dataclass
class Chip:
    """A collection or person beside the prints, linking to their photos."""

    name: str
    count: int
    # 1 to CLOUD_SIZES, larger for more photos
    size: int
    href: str
    # the chosen one: its link clears the filter
    current: bool


def _browse(path: str, query: QueryDict, visible: QuerySet) -> dict:
    """The collections and people beside the prints: each links to its photos,
    keeping the other filters and counted within them; the chosen one links back
    to all. The most photographed people come first; everyone, by name, folds."""
    people = _chips(Person, PERSON, path, query, visible)
    top = sorted(people, key=lambda chip: -chip.count)[: settings.GALLERY_TOP_PEOPLE]
    return {
        "browse_collections": _chips(Collection, COLLECTION, path, query, visible),
        "browse_top_people": top,
        "browse_everyone": people if len(people) > len(top) else [],
        # a phone keeps the fold open while one is chosen, so it shows
        "browse_open": any(query.get(key) for key in (PERSON, COLLECTION)),
    }


def _chips(
    model: type[Model], key: str, path: str, query: QueryDict, visible: QuerySet
) -> list[Chip]:
    """A chip for each row of the model on the photos the other filters leave."""
    others = _without(query, key)
    within = filtered(visible, GalleryFilterForm(others))
    current = query.get(key, "")
    listed = Q(photos__in=within.values("pk"))
    # the chosen one stays, with 0, so it can still be cleared
    shown = listed | Q(pk=current) if is_number(current) else listed
    rows = (
        model.objects.filter(shown)
        .annotate(count=Count("photos", filter=listed, distinct=True))
        .order_by("name")
    )
    rows = list(rows)
    most = max((row.count for row in rows), default=0)
    chips = []
    for row in rows:
        chosen = str(row.pk) == current
        chips.append(
            Chip(
                name=row.name,
                count=row.count,
                size=_cloud_size(row.count, most),
                href=_address(path, others, {} if chosen else {key: row.pk}),
                current=chosen,
            )
        )
    return chips


def _cloud_size(count: int, most: int) -> int:
    """1 to CLOUD_SIZES: the more photos, the larger the name, on a log scale so a
    few large families do not leave everyone else the smallest."""
    if count <= 1 or most <= 1:
        return 1
    return 1 + round((CLOUD_SIZES - 1) * math.log(count) / math.log(most))


def _decades(photos: QuerySet) -> list[int]:
    years = photos.exclude(year__isnull=True).values_list("year", flat=True)
    return sorted({decade_of(year) for year in years})


def filtered(photos: QuerySet, filters: GalleryFilterForm) -> QuerySet:
    """The photos the gallery's filters and search leave; all when the filters
    are not valid."""
    if not filters.is_valid():
        return photos

    data = filters.cleaned_data
    if data[DECADE] == UNDATED:
        photos = photos.filter(year__isnull=True)
    elif data[DECADE]:
        start = int(data[DECADE])
        photos = photos.filter(year__gte=start, year__lt=start + 10)
    if data[PERSON]:
        photos = photos.filter(people=data[PERSON])
    if data[PLACE]:
        photos = photos.filter(place=data[PLACE])
    if data[COLLECTION]:
        photos = photos.filter(collections=data[COLLECTION])
    if data[WRITING]:
        photos = photos.exclude(back_thumb="")
    if words := tidy_name(data[SEARCH])[:SEARCH_LENGTH]:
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
