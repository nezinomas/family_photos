import math
import mimetypes
import tempfile
from pathlib import Path, PurePosixPath

from django.conf import settings
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.core.files.storage import default_storage
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.db.models import Count, F, Prefetch, Q
from django.http import FileResponse, Http404, HttpResponse, JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.cache import patch_vary_headers
from django.utils.http import (
    content_disposition_header,
    url_has_allowed_host_and_scheme,
    urlencode,
)
from django.utils.translation import gettext as _
from vanilla import DeleteView, GenericModelView, GenericView, UpdateView

from ..users.models import User
from ..users.views import StaffOnlyMixin
from .forms import (
    NEWEST,
    UNDATED,
    ArchiveUploadForm,
    CommentForm,
    GalleryFilterForm,
    PersonMergeForm,
    PhotoForm,
    PhotoMergeForm,
    UploadForm,
)
from .models import Batch, Collection, Comment, Person, Photo, Place, Revision, Tag
from .services.archive_import import ArchiveError, ArchiveImport
from .services.archive_upload import ArchiveUnpack, UploadError
from .services.duplicates import PhotoMerge, closest, lookalikes
from .services.person_merge import PersonMerge
from .services.photo_upload import MAX_BYTES, PhotoUpload
from .services.revisions import RevisionRecord, RevisionRestore
from .services.upload_pairing import NO_FRONT, SAME_SIDE_TWICE

PAGE_SIZE = 60
# tiles above the fold load at once; the rest wait until scrolled near
EAGER_TILES = 12
# the query parameter naming the photo open in the full-screen viewer
VIEWER_SHOWS = "rodyti"
# people beside the prints before "Visi žmonės" folds the rest
TOP_PEOPLE = 12
# the steps of the collections' and people's type, by their photo count
CLOUD_SIZES = 4
# with ?iki=N, at most this many pages come back together
MAX_PAGES = 10
# decades oldest first, undated last; the photo page steps through the same order
GALLERY_ORDER = (F("year").asc(nulls_last=True), "number")
NEWEST_ORDER = (F("year").desc(nulls_last=True), "number")
MEDIA_MAX_AGE = 24 * 60 * 60
# the full-size sides are only linked to download; the copies show in the page
ORIGINALS = ("front", "back")


# what a tile needs, for the gallery and a person's page
TILE_FIELDS = (
    "number",
    "front_thumb",
    "back_thumb",
    "web_width",
    "web_height",
    "year",
    "year_precision",
    "place__name",
)


class GalleryListMixin:
    """The photos the gallery lists for this request: only those the member may
    see, filtered and searched, in the chosen order. The gallery and the viewer
    both read them here, so neither lists a photo the other would not."""

    def listed(self):
        visible = Photo.objects.visible_to(self.request.user)
        filters = GalleryFilterForm(self.request.GET)
        newest = self.request.GET.get("tvarka") == NEWEST
        ordered = filters.filter(visible).order_by(*_order(newest))
        return visible, filters, ordered, newest


class Gallery(GalleryListMixin, GenericView):
    """One page of tiles, or with ?iki=N the pages loaded so far; an htmx request
    for the next page gets only its tiles, to append."""

    template_name = "photos/gallery.html"
    fragment_name = "photos/_tiles.html"

    def get(self, request):
        visible, filters, ordered, newest = self.listed()
        photos = ordered.select_related("place").only(*TILE_FIELDS)
        paginator = Paginator(photos, PAGE_SIZE)
        loaded = _number(request.GET.get("iki"))
        asked = _number(request.GET.get("page"))
        fragment = "HX-Request" in request.headers
        if fragment and asked > paginator.num_pages:
            # photos were hidden since the page before: nothing more to append
            return HttpResponse(status=204)
        last = paginator.get_page(loaded or asked or 1)
        first = max(1, last.number - MAX_PAGES + 1) if loaded else last.number
        start = (first - 1) * PAGE_SIZE
        tiles = list(photos[start : last.end_index()])
        # appended tiles continue the decade the page before ended in; a whole page
        # opens with its heading
        before = START
        if fragment and start:
            before = ordered.values_list("year", flat=True)[start - 1]
        _mark_decades(tiles, before)

        query = request.GET.copy()
        # the photo open in the viewer is the viewer's, not part of the gallery's links
        query.pop(VIEWER_SHOWS, None)
        this_page = f"{request.path}?{query.urlencode()}" if query else request.path
        query.pop("page", None)
        query.pop("iki", None)
        replace = query.copy()
        replace["iki"] = last.number
        here = f"{reverse('photos:gallery')}?{replace.urlencode()}"
        context = self.get_context_data(
            tiles=tiles,
            count=paginator.count,
            more=_with_page(query, last.next_page_number()) if last.has_next() else "",
            earlier=_with_page(query, first - 1) if first > 1 else "",
            undated_count=ordered.filter(year__isnull=True).count(),
            eager_tiles=0 if fragment else EAGER_TILES,
            page_size=PAGE_SIZE,
            order_query=f"tvarka={NEWEST}&" if newest else "",
            # back from a photo opened from appended tiles lands on all pages so far
            return_to=here if fragment else this_page,
        )
        if fragment:
            response = render(request, self.fragment_name, context)
            response["HX-Replace-Url"] = here
        else:
            decades = _decades(visible)
            # an invalid form filters nothing, so no decade is current
            valid = filters.is_valid()
            decade = filters.cleaned_data["decade"] if valid else ""
            toggle = query.copy()
            if newest:
                toggle.pop("tvarka")
            else:
                toggle["tvarka"] = NEWEST
            context |= {
                "filters": filters,
                "newest": newest,
                "order_toggle": toggle.urlencode(),
                "decades": decades,
                "decade_links": _decade_links(request.path, query, decades, decade),
                **_browse(request.path, query, visible),
                # a filter not shown in its own list (the decades, the names): a
                # phone keeps the form open
                "filters_in_use": valid
                and any(
                    filters.cleaned_data[key] for key in ("place", "paieska", "uzrasas")
                ),
                "undated": UNDATED,
                "people": Person.objects.filter(photos__in=visible).distinct(),
                "places": Place.objects.filter(photos__in=visible).distinct(),
                "collections": Collection.objects.filter(photos__in=visible).distinct(),
                # a submitted form sends its empty fields too: only a value filters
                "filtered": any(
                    value for key, value in query.items() if key != "tvarka"
                ),
                "order_only": f"tvarka={NEWEST}" if newest else "",
            }
            response = self.render_to_response(context)
        patch_vary_headers(response, ["HX-Request"])
        return response


class ViewerList(GalleryListMixin, GenericView):
    """Every photo of the gallery's current filter, in its order, for the
    full-screen viewer; the page number is ignored."""

    def get(self, request):
        _, _, ordered, newest = self.listed()
        photos = ordered.select_related("place").only(*VIEWER_FIELDS)
        order = f"?tvarka={NEWEST}" if newest else ""
        response = JsonResponse(
            {"photos": [_viewer_entry(photo, order) for photo in photos]}
        )
        response["Cache-Control"] = "private, no-store"
        return response


VIEWER_FIELDS = (
    "number",
    "front_web",
    "back_web",
    "year",
    "year_precision",
    "place__name",
)


def _viewer_entry(photo: Photo, order: str) -> dict:
    entry = {
        "number": photo.label,
        "label": photo.caption,
        "front": photo.cover_web.url,
        "page": reverse("photos:photo", args=[photo.number]) + order,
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


START = object()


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


# the photos just uploaded together, listed on the upload page to describe next
UPLOADED = "ikelta"


class Upload(GenericView):
    template_name = "photos/upload.html"
    form_class = UploadForm

    def get(self, request):
        return self.render_to_response(
            self.get_context_data(form=self.get_form(), uploaded=self._uploaded())
        )

    def get_context_data(self, **kwargs):
        # the drop zone checks the same as the form before sending (upload_drop.js)
        return super().get_context_data(
            max_bytes=MAX_BYTES,
            max_total=UploadForm.MAX_TOTAL_MB * 1024 * 1024,
            no_front=NO_FRONT,
            same_side_twice=SAME_SIDE_TWICE,
            **kwargs,
        )

    def post(self, request):
        form = self.get_form(data=request.POST, files=request.FILES)
        if not form.is_valid():
            return self.render_to_response(self.get_context_data(form=form))

        data = form.cleaned_data
        # all or none: a failure on the third photo leaves no first two to upload again
        with transaction.atomic():
            photos = [
                PhotoUpload.run(front, back, data["phone"])
                for front, back in data["photos"]
            ]
        # only a photo this member may see is named; one query for them all
        others = list(
            Photo.objects.visible_to(request.user).values_list(
                "pk", "number", "front_hash"
            )
        )
        for photo in photos:
            rest = [(number, hash_) for pk, number, hash_ in others if pk != photo.pk]
            if like := closest(photo.front_hash, rest):
                like = f"{like[0]:04d}"
                if len(photos) == 1:
                    text = _("Looks like %(number)s") % {"number": like}
                else:
                    text = _("%(new)s looks like %(number)s") % {
                        "new": photo.label,
                        "number": like,
                    }
                messages.warning(request, text)
        if len(photos) == 1:
            return redirect("photos:photo_edit", number=photos[0].number)
        numbers = ",".join(str(photo.number) for photo in photos)
        return redirect(f"{reverse('photos:upload')}?{UPLOADED}={numbers}")

    def _uploaded(self) -> list[Photo]:
        """The photos ?ikelta= names that this member may see, to describe next."""
        given = self.request.GET.get(UPLOADED, "").split(",")[: UploadForm.MAX_FILES]
        # plain ASCII digits, no longer than a photo number: "²" or a run of
        # thousands of digits would not convert or not fit the column
        numbers = [int(n) for n in given if n.isascii() and n.isdigit() and len(n) <= 6]
        return list(
            Photo.objects.visible_to(self.request.user)
            .filter(number__in=numbers)
            .only(*TILE_FIELDS)
            .order_by("number")
        )


def _return_to(request) -> str:
    """The page a photo was opened from, passed as ?next=; only a page of this site."""
    target = request.GET.get("next", "")
    if target.startswith("/") and url_has_allowed_host_and_scheme(
        target, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    ):
        return target
    return ""


def _keep(request) -> str:
    """The query that carries the order and the return on to the next photo page."""
    query = {"tvarka": NEWEST} if request.GET.get("tvarka") == NEWEST else {}
    if target := _return_to(request):
        query["next"] = target
    return "?" + urlencode(query) if query else ""


def _keep_toward(request, photo: Photo | None, newest: bool) -> str:
    """The query for a neighbour: the order, and the return to the same page,
    landing on the neighbour's tile."""
    query = {"tvarka": NEWEST} if newest else {}
    target = _return_to(request)
    if target and photo is not None:
        page = target.partition("#")[0]
        query["next"] = f"{page}#nuotrauka-{photo.number}"
    return "?" + urlencode(query) if query else ""


def _order(newest: bool) -> tuple:
    return NEWEST_ORDER if newest else GALLERY_ORDER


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
        within = GalleryFilterForm(others).filter(visible)
        current = query.get(key, "")
        listed = Q(photos__in=within.values("pk"))
        # the chosen one stays, with 0, so it can still be cleared
        shown = listed | Q(pk=current) if current.isdigit() else listed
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
    top = sorted(people, key=lambda person: -person.count)[:TOP_PEOPLE]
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


class PhotoPage(GenericModelView):
    template_name = "photos/photo.html"
    lookup_field = "number"
    context_object_name = "photo"

    def get_queryset(self):
        return (
            Photo.objects.visible_to(self.request.user)
            .select_related("place")
            .prefetch_related(
                Prefetch("tags", queryset=Tag.objects.select_related("person")),
                "collections",
            )
        )

    def get(self, request, number):
        self.object = self.get_object()
        return self.render_to_response(
            self.get_context_data(comment_form=CommentForm())
        )

    def get_context_data(self, **kwargs):
        visible = Photo.objects.visible_to(self.request.user)
        newest = self.request.GET.get("tvarka") == NEWEST
        before, after = _sides(self.object, newest)
        backwards = F("year").asc if newest else F("year").desc
        previous = (
            visible.filter(before)
            .order_by(backwards(nulls_first=True), "-number")
            .first()
        )
        following = visible.filter(after).order_by(*_order(newest)).first()
        return super().get_context_data(
            comments=self.object.comments.select_related("author"),
            previous=previous,
            next=following,
            keep_previous=_keep_toward(self.request, previous, newest),
            keep_next=_keep_toward(self.request, following, newest),
            lookalikes=lookalikes(self.object) if self.request.user.is_staff else [],
            close=_return_to(self.request) or reverse("photos:gallery"),
            keep=_keep(self.request),
            **kwargs,
        )


def _sides(photo: Photo, newest: bool) -> tuple[Q, Q]:
    """The photos before and after this one in the gallery's order."""
    if photo.year is None:
        undated = Q(year__isnull=True)
        return (
            Q(year__isnull=False) | undated & Q(number__lt=photo.number),
            undated & Q(number__gt=photo.number),
        )
    same_year = Q(year=photo.year)
    earlier, later = Q(year__lt=photo.year), Q(year__gt=photo.year)
    if newest:
        earlier, later = later, earlier
    return (
        earlier | same_year & Q(number__lt=photo.number),
        later | Q(year__isnull=True) | same_year & Q(number__gt=photo.number),
    )


class CommentCreate(PhotoPage):
    http_method_names = ["post"]

    def post(self, request, number):
        self.object = self.get_object()
        form = CommentForm(request.POST)
        if not form.is_valid():
            response = self.render_to_response(self.get_context_data(comment_form=form))
            response.status_code = 400
            return response

        form.instance.photo = self.object
        form.instance.author = request.user
        form.save()
        return redirect(
            reverse("photos:photo", args=[number]) + _keep(request) + "#komentarai"
        )


class CommentChange:
    """A comment on a photo the member may see; another's answers 403."""

    def get_queryset(self):
        visible = Photo.objects.visible_to(self.request.user)
        return Comment.objects.filter(photo__in=visible).select_related("photo")

    def get_object(self):
        comment = super().get_object()
        if not self.may_change(comment):
            raise PermissionDenied
        return comment

    def may_change(self, comment: Comment) -> bool:
        return comment.author_id == self.request.user.pk

    def get_success_url(self):
        return (
            reverse("photos:photo", args=[self.object.photo.number])
            + _keep(self.request)
            + "#komentarai"
        )

    def get_context_data(self, **kwargs):
        return super().get_context_data(
            back=self.get_success_url(), photo=self.object.photo, **kwargs
        )


class CommentUpdate(CommentChange, UpdateView):
    template_name = "photos/comment_edit.html"
    form_class = CommentForm
    context_object_name = "comment"

    def form_valid(self, form):
        if form.has_changed():
            form.instance.edited_at = timezone.now()
        return super().form_valid(form)


class CommentDelete(CommentChange, DeleteView):
    """The author deletes their comment; an administrator deletes any."""

    template_name = "photos/comment_delete.html"
    context_object_name = "comment"

    def may_change(self, comment: Comment) -> bool:
        return self.request.user.is_staff or super().may_change(comment)


class PhotoEdit(UpdateView):
    template_name = "photos/photo_edit.html"
    form_class = PhotoForm
    lookup_field = "number"
    context_object_name = "photo"

    def get_queryset(self):
        return Photo.objects.visible_to(self.request.user)

    def get_success_url(self):
        return reverse("photos:photo", args=[self.object.number]) + _keep(self.request)

    def form_valid(self, form):
        photos = Photo.objects.filter(pk=self.object.pk)
        with RevisionRecord.around(photos, self.request.user):
            return super().form_valid(form)

    def get_context_data(self, **kwargs):
        # suggestions only from photos this member may see: a name on a hidden
        # photo stays out of sight
        visible = Photo.objects.visible_to(self.request.user)
        return super().get_context_data(
            people=Person.objects.filter(photos__in=visible)
            .distinct()
            .values_list("name", flat=True),
            places=Place.objects.filter(photos__in=visible)
            .distinct()
            .values_list("name", flat=True),
            collections=Collection.objects.filter(photos__in=visible)
            .distinct()
            .values_list("name", flat=True),
            back=reverse("photos:photo", args=[self.object.number])
            + _keep(self.request),
            **kwargs,
        )


class History(StaffOnlyMixin, GenericModelView):
    """A photo's revisions, newest first, for administrators, who restore one.

    Members do not see it: a name or tag someone removed stays out of their sight.
    """

    template_name = "photos/history.html"
    queryset = Photo.objects.all()
    lookup_field = "number"
    context_object_name = "photo"

    def get(self, request, number):
        self.object = self.get_object()
        revisions = self.object.revisions.select_related("author")
        return self.render_to_response(self.get_context_data(revisions=revisions))


class Restore(StaffOnlyMixin, GenericModelView):
    lookup_field = "pk"

    def get_queryset(self):
        return Revision.objects.filter(photo__number=self.kwargs["number"])

    def post(self, request, number, pk):
        RevisionRestore.run(self.get_object(), request.user)
        return redirect("photos:photo", number=number)


class PhotoMergeView(StaffOnlyMixin, GenericModelView):
    """A duplicate merged into the photo it copies; the lookalikes are offered."""

    template_name = "photos/merge.html"
    queryset = Photo.objects.all()
    lookup_field = "number"
    context_object_name = "photo"

    def get(self, request, number):
        self.object = self.get_object()
        like = lookalikes(self.object)
        form = PhotoMergeForm(
            photo=self.object, initial={"kept": next(iter(like), None)}
        )
        return self._render(form, like)

    def post(self, request, number):
        self.object = self.get_object()
        form = PhotoMergeForm(request.POST, photo=self.object)
        if not form.is_valid():
            response = self._render(form, lookalikes(self.object))
            response.status_code = 400
            return response
        kept = form.cleaned_data["kept"]
        if not PhotoMerge.run(kept, self.object, request.user):
            messages.error(request, _("One of the two photos is hidden."))
            return redirect("photos:photo_merge", number=number)
        return redirect("photos:photo", number=kept.number)

    def _render(self, form, like: list[int]):
        photos = Photo.objects.filter(number__in=like).only(
            "number", "front_thumb", "back_thumb"
        )
        order = {number: i for i, number in enumerate(like)}
        return self.render_to_response(
            self.get_context_data(
                form=form, lookalikes=sorted(photos, key=lambda p: order[p.number])
            )
        )


class PersonPage(GenericModelView):
    template_name = "photos/person.html"
    queryset = Person.objects.all()
    context_object_name = "person"

    def get(self, request, pk):
        self.object = self.get_object()
        photos = (
            Photo.objects.visible_to(request.user)
            .filter(tags__person=self.object)
            .select_related("place")
            .only(*TILE_FIELDS)
            .order_by(*GALLERY_ORDER)
        )
        # a name seen only on photos withheld from this member stays unknown
        if not request.user.is_staff and not photos.exists():
            raise Http404
        context = self.get_context_data(
            photos=photos,
            eager_tiles=EAGER_TILES,
            return_to=request.get_full_path(),
            claimed_by=User.objects.filter(person=self.object).first(),
            merge_form=PersonMergeForm(person=self.object)
            if request.user.is_staff
            else None,
        )
        return self.render_to_response(context)


class PersonClaim(GenericModelView):
    """ "This is me": a member links themselves to a person, or undoes it."""

    def get_queryset(self):
        visible = Photo.objects.visible_to(self.request.user)
        return Person.objects.filter(photos__in=visible).distinct()

    def post(self, request, pk):
        person = self.get_object()
        user = request.user
        if "undo" in request.POST:
            if user.person_id == person.pk:
                user.person = None
                user.save(update_fields=["person"])
        elif user.person_id != person.pk:
            # one person a member, and one member a person
            if user.person_id or User.objects.filter(person=person).exists():
                raise PermissionDenied
            user.person = person
            try:
                with transaction.atomic():
                    user.save(update_fields=["person"])
            except IntegrityError:
                # another member claimed them a moment ago
                raise PermissionDenied from None
        return redirect("photos:person", pk=person.pk)


class PersonMergeView(StaffOnlyMixin, GenericModelView):
    queryset = Person.objects.all()

    def post(self, request, pk):
        person = self.get_object()
        form = PersonMergeForm(request.POST, person=person)
        if not form.is_valid():
            messages.error(request, form.errors["other"][0])
        elif not PersonMerge.run(
            person, other := form.cleaned_data["other"], request.user
        ):
            messages.warning(
                request,
                _("%(name)s was linked to a member; that link is removed.")
                % {"name": other.name},
            )
        return redirect("photos:person", pk=person.pk)


class TagRemove(GenericModelView):
    """A member takes their own tag off a photo, after saying yes on a page that
    asks; another's answers 403."""

    template_name = "photos/tag_remove.html"
    lookup_field = "pk"
    context_object_name = "tag"

    def get_queryset(self):
        visible = Photo.objects.visible_to(self.request.user)
        return Tag.objects.filter(photo__in=visible).select_related("photo")

    def get_object(self):
        tag = super().get_object()
        person = self.request.user.person_id
        if person is None or tag.person_id != person:
            raise PermissionDenied
        return tag

    def back(self, tag: Tag) -> str:
        return reverse("photos:photo", args=[tag.photo.number]) + _keep(self.request)

    def get(self, request, pk):
        self.object = self.get_object()
        return self.render_to_response(
            self.get_context_data(back=self.back(self.object), photo=self.object.photo)
        )

    def post(self, request, pk):
        tag = self.get_object()
        with RevisionRecord.around(Photo.objects.filter(pk=tag.photo_id), request.user):
            tag.delete()
        return redirect(self.back(tag))


class Media(GenericView):
    def get(self, request, path):
        if not _may_see(request.user, path) or not default_storage.exists(path):
            raise Http404

        content_type = mimetypes.guess_type(path)[0] or "application/octet-stream"
        if settings.MEDIA_ACCEL_PREFIX:
            response = HttpResponse(content_type=content_type)
            response["X-Accel-Redirect"] = settings.MEDIA_ACCEL_PREFIX + path
        else:
            response = FileResponse(
                default_storage.open(path, "rb"), content_type=content_type
            )
        response["Cache-Control"] = f"private, max-age={MEDIA_MAX_AGE}"
        file = PurePosixPath(path)
        if file.stem in ORIGINALS:
            response["Content-Disposition"] = content_disposition_header(
                as_attachment=True, filename=f"{file.parts[1]}-{file.name}"
            )
        return response


def _may_see(user, path: str) -> bool:
    parts = PurePosixPath(path).parts
    if len(parts) < 3 or ".." in parts or "\\" in path:
        return False
    if parts[0] == "batches":
        return user.is_staff
    # plain ASCII digits: int() cannot read "²", which isdigit() lets through
    if parts[0] != "photos" or not (parts[1].isascii() and parts[1].isdigit()):
        return False
    if parts[2].casefold() == "previous" and not user.is_staff:
        return False
    return Photo.objects.visible_to(user).filter(number=int(parts[1])).exists()


class Review(StaffOnlyMixin, GenericView):
    template_name = "photos/review.html"
    form_class = ArchiveUploadForm

    def get(self, request):
        return self._render(self.get_form())

    def post(self, request):
        form = self.get_form(data=request.POST, files=request.FILES)
        if not form.is_valid():
            return self._render(form)

        with tempfile.TemporaryDirectory() as folder:
            try:
                root = ArchiveUnpack.run(form.cleaned_data["archive"], Path(folder))
                report = ArchiveImport.run(root)
            except (UploadError, ArchiveError) as e:
                messages.error(request, str(e))
                return redirect("photos:review")

        messages.success(request, report.summary())
        for notice in report.notices():
            messages.warning(request, notice)
        for error in report.errors:
            messages.warning(request, error)
        return redirect("photos:review")

    def _render(self, form):
        batches = Batch.objects.order_by("-number").annotate(
            total=Count("photos"),
            hidden=Count(
                "photos",
                filter=Q(photos__published=False) | Q(photos__hidden_at__isnull=False),
            ),
            problems=Count(
                "photos",
                filter=Q(
                    photos__status__in=[
                        Photo.Status.BACK_MISSING,
                        Photo.Status.BACK_WITHOUT_FRONT,
                    ]
                ),
            ),
        )
        return self.render_to_response(
            self.get_context_data(form=form, batches=batches)
        )


class BatchReview(StaffOnlyMixin, GenericModelView):
    template_name = "photos/batch.html"
    queryset = Batch.objects.all()
    lookup_field = "number"
    context_object_name = "batch"

    def get(self, request, number):
        self.object = self.get_object()
        context = self.get_context_data(photos=self.object.photos.all())
        return self.render_to_response(context)


class BatchPublish(StaffOnlyMixin, GenericModelView):
    queryset = Batch.objects.all()
    lookup_field = "number"

    def post(self, request, number):
        photos = self.get_object().photos
        with transaction.atomic():
            photos.update(published=True)
            photos.filter(shown_at__isnull=True, hidden_at__isnull=True).update(
                shown_at=timezone.now()
            )
        return redirect("photos:batch", number=number)


class PhotoToggle(StaffOnlyMixin, GenericModelView):
    queryset = Photo.objects.select_related("batch")
    lookup_field = "number"

    def post(self, request, number):
        item = self.get_object()
        row = Photo.objects.filter(pk=item.pk)
        # conditional updates, so a batch published meanwhile keeps its shown_at
        with transaction.atomic():
            if item.hidden_at:
                row.update(hidden_at=None)
                row.filter(published=True, shown_at__isnull=True).update(
                    shown_at=timezone.now()
                )
            else:
                row.update(hidden_at=timezone.now())
        return redirect("photos:batch", number=item.batch.number)
