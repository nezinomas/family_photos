import mimetypes
import tempfile
from pathlib import Path, PurePosixPath

from django.conf import settings
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.core.files.storage import default_storage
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
    ArchiveUploadForm,
    CommentForm,
    PersonMergeForm,
    PhotoForm,
    PhotoMergeForm,
    UploadForm,
)
from .models import Batch, Collection, Comment, Person, Photo, Place, Revision, Tag
from .services.archive_import import ArchiveError, ArchiveImport
from .services.archive_upload import ArchiveUnpack, UploadError
from .services.duplicates import PhotoMerge, closest, lookalikes
from .services.gallery import (
    EAGER_TILES,
    GALLERY_ORDER,
    TILE_FIELDS,
    GalleryPage,
    NothingToAppendError,
    ViewerPhotos,
    order,
)
from .services.person_merge import PersonMerge
from .services.photo_upload import MAX_BYTES, PhotoUpload
from .services.revisions import RevisionRecord, RevisionRestore
from .services.upload_pairing import NO_FRONT, SAME_SIDE_TWICE

MEDIA_MAX_AGE = 24 * 60 * 60
# the full-size sides are only linked to download; the copies show in the page
ORIGINALS = ("front", "back")


class Gallery(GenericView):
    """One page of tiles, or with ?iki=N the pages loaded so far; an htmx request
    for the next page gets only its tiles, to append."""

    template_name = "photos/gallery.html"
    fragment_name = "photos/_tiles.html"

    def get(self, request):
        fragment = "HX-Request" in request.headers
        try:
            page = GalleryPage.load(request.user, request.GET, request.path, fragment)
        except NothingToAppendError:
            return HttpResponse(status=204)
        context = self.get_context_data(**page.context)
        if fragment:
            response = render(request, self.fragment_name, context)
            response["HX-Replace-Url"] = page.here
        else:
            response = self.render_to_response(context)
        patch_vary_headers(response, ["HX-Request"])
        return response


class ViewerList(GenericView):
    """Every photo of the gallery's current filter, in its order, for the
    full-screen viewer."""

    def get(self, request):
        photos = ViewerPhotos.load(request.user, request.GET)
        response = JsonResponse({"photos": photos.entries})
        response["Cache-Control"] = "private, no-store"
        return response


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
        following = visible.filter(after).order_by(*order(newest)).first()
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
