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
from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import redirect
from django.urls import reverse
from django.utils import timezone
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
    UNDATED,
    ArchiveUploadForm,
    CommentForm,
    GalleryFilterForm,
    PersonMergeForm,
    PhotoForm,
    PhotoMergeForm,
    UploadForm,
)
from .models import Batch, Comment, Person, Photo, Place, Revision, Tag
from .services.archive_import import ArchiveError, ArchiveImport
from .services.archive_upload import ArchiveUnpack, UploadError
from .services.duplicates import PhotoMerge, closest, lookalikes
from .services.person_merge import PersonMerge
from .services.photo_upload import PhotoUpload
from .services.revisions import RevisionRecord, RevisionRestore

PAGE_SIZE = 60
# tiles above the fold load at once; the rest wait until scrolled near
EAGER_TILES = 12
# decades oldest first, undated last; the photo page steps through the same order
GALLERY_ORDER = (F("year").asc(nulls_last=True), "number")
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


class Gallery(GenericView):
    template_name = "photos/gallery.html"

    def get(self, request):
        visible = Photo.objects.visible_to(request.user)
        filters = GalleryFilterForm(request.GET)
        filtered = filters.filter(visible)
        photos = (
            filtered.select_related("place").only(*TILE_FIELDS).order_by(*GALLERY_ORDER)
        )
        page = Paginator(photos, PAGE_SIZE).get_page(request.GET.get("page"))
        query = request.GET.copy()
        query.pop("page", None)

        context = self.get_context_data(
            page=page,
            filters=filters,
            decades=_decades(visible),
            undated=UNDATED,
            undated_count=filtered.filter(year__isnull=True).count(),
            eager_tiles=EAGER_TILES,
            people=Person.objects.filter(photos__in=visible).distinct(),
            places=Place.objects.filter(photos__in=visible).distinct(),
            query=query.urlencode(),
            return_to=request.get_full_path(),
        )
        return self.render_to_response(context)


class Upload(GenericView):
    template_name = "photos/upload.html"
    form_class = UploadForm

    def get(self, request):
        return self.render_to_response(self.get_context_data(form=self.get_form()))

    def post(self, request):
        form = self.get_form(data=request.POST, files=request.FILES)
        if not form.is_valid():
            return self.render_to_response(self.get_context_data(form=form))

        data = form.cleaned_data
        photo = PhotoUpload.run(data["front"], data["back"], data["phone"])
        # only a photo this member may see is named
        others = (
            Photo.objects.visible_to(request.user)
            .exclude(pk=photo.pk)
            .values_list("number", "front_hash")
        )
        if like := closest(photo.front_hash, others):
            messages.warning(
                request, _("Looks like %(number)s") % {"number": f"{like[0]:04d}"}
            )
        return redirect("photos:photo_edit", number=photo.number)


def _return_to(request) -> str:
    """The page a photo was opened from, passed as ?next=; only a page of this site."""
    target = request.GET.get("next", "")
    if target.startswith("/") and url_has_allowed_host_and_scheme(
        target, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    ):
        return target
    return ""


def _keep(request) -> str:
    """The query that carries the return on to the next photo page."""
    target = _return_to(request)
    return "?" + urlencode({"next": target}) if target else ""


def _keep_toward(request, photo: Photo | None) -> str:
    """The return for a neighbour: the same page, landing on the neighbour's tile."""
    target = _return_to(request)
    if not target or photo is None:
        return ""
    page = target.partition("#")[0]
    return "?" + urlencode({"next": f"{page}#nuotrauka-{photo.number}"})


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
                Prefetch("tags", queryset=Tag.objects.select_related("person"))
            )
        )

    def get(self, request, number):
        self.object = self.get_object()
        return self.render_to_response(
            self.get_context_data(comment_form=CommentForm())
        )

    def get_context_data(self, **kwargs):
        visible = Photo.objects.visible_to(self.request.user)
        before, after = _sides(self.object)
        previous = (
            visible.filter(before)
            .order_by(F("year").desc(nulls_first=True), "-number")
            .first()
        )
        following = visible.filter(after).order_by(*GALLERY_ORDER).first()
        return super().get_context_data(
            comments=self.object.comments.select_related("author"),
            previous=previous,
            next=following,
            keep_previous=_keep_toward(self.request, previous),
            keep_next=_keep_toward(self.request, following),
            lookalikes=lookalikes(self.object) if self.request.user.is_staff else [],
            close=_return_to(self.request) or reverse("photos:gallery"),
            keep=_keep(self.request),
            **kwargs,
        )


def _sides(photo: Photo) -> tuple[Q, Q]:
    """The photos before and after this one in GALLERY_ORDER."""
    if photo.year is None:
        undated = Q(year__isnull=True)
        return (
            Q(year__isnull=False) | undated & Q(number__lt=photo.number),
            undated & Q(number__gt=photo.number),
        )
    same_year = Q(year=photo.year)
    return (
        Q(year__lt=photo.year) | same_year & Q(number__lt=photo.number),
        Q(year__gt=photo.year)
        | Q(year__isnull=True)
        | same_year & Q(number__gt=photo.number),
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
    if parts[0] != "photos" or not parts[1].isdigit():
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
