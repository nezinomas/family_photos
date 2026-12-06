from django.conf import settings
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.core.files.storage import default_storage
from django.db.models import QuerySet
from django.http import (
    FileResponse,
    Http404,
    HttpRequest,
    HttpResponse,
    JsonResponse,
    QueryDict,
)
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.cache import patch_vary_headers
from django.utils.datastructures import MultiValueDict
from django.utils.http import content_disposition_header
from django.utils.translation import gettext as _
from vanilla import DeleteView, GenericModelView, GenericView, UpdateView

from ..users.mixins import StaffOnlyMixin
from .forms import (
    ArchiveUploadForm,
    CommentForm,
    PersonMergeForm,
    PhotoForm,
    PhotoMergeForm,
    UploadForm,
)
from .models import Batch, Comment, Person, Photo, Tag
from .navigation import keep, keep_toward, return_to
from .numbers import numbers_in
from .query import NEWEST, ORDER, UPLOADED
from .services.archive_unpack import UploadError
from .services.archive_upload import ArchiveUpload
from .services.details_edit import PhotoDetailsEdit
from .services.duplicates import Lookalikes
from .services.gallery import (
    GalleryPage,
    NothingToAppendError,
    ViewerPhotos,
)
from .services.manifest import ArchiveError
from .services.media_access import MediaAccess, MediaFile
from .services.member_upload import MemberUpload
from .services.model_services import (
    BatchModelService,
    CommentModelService,
    PersonModelService,
    PhotoModelService,
    RevisionModelService,
    TagModelService,
)
from .services.person_claim import ClaimRefusedError, PersonClaim
from .services.person_merge import PersonMerge
from .services.photo_details import PhotoDetails
from .services.photo_merge import PhotoMerge
from .services.publishing import BatchPublication, PhotoVisibility
from .services.revisions import RevisionRestore
from .services.tag_removal import TagRemoval
from .services.upload_pairing import NO_FRONT, SAME_SIDE_TWICE, SIDE_PATTERN


class Gallery(GenericView):
    """One page of tiles, or with ?iki=N the pages loaded so far; an htmx request
    for the next page gets only its tiles, to append."""

    template_name = "photos/gallery.html"
    fragment_name = "photos/_tiles.html"

    def get(self, request: HttpRequest) -> HttpResponse:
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

    def get(self, request: HttpRequest) -> HttpResponse:
        photos = ViewerPhotos.load(request.user, request.GET)
        response = JsonResponse({"photos": photos.entries})
        response["Cache-Control"] = "private, no-store"
        return response


class Upload(GenericView):
    template_name = "photos/upload.html"
    form_class = UploadForm

    def get(self, request: HttpRequest) -> HttpResponse:
        return self.render_to_response(
            self.get_context_data(form=self.get_form(), uploaded=self._uploaded())
        )

    def get_context_data(self, **kwargs) -> dict:
        # the drop zone checks the same as the form before sending (upload_drop.js)
        return super().get_context_data(
            **UploadForm.limits(),
            no_front=NO_FRONT,
            same_side_twice=SAME_SIDE_TWICE,
            side_pattern=SIDE_PATTERN,
            **kwargs,
        )

    def post(self, request: HttpRequest) -> HttpResponse:
        form = self.get_form(data=request.POST, files=request.FILES)
        if not form.is_valid():
            return self.render_to_response(self.get_context_data(form=form))

        data = form.cleaned_data
        uploaded = MemberUpload.run(
            data["photos"], data["phone"], request.user, timezone.now()
        )
        for text in uploaded.warnings:
            messages.warning(request, text)
        photos = uploaded.photos
        if len(photos) == 1:
            return redirect("photos:photo_edit", number=photos[0].number)
        numbers = ",".join(str(photo.number) for photo in photos)
        return redirect(f"{reverse('photos:upload')}?{UPLOADED}={numbers}")

    def _uploaded(self) -> list[Photo]:
        """The photos ?ikelta= names that this member may see, to describe next."""
        given = self.request.GET.get(UPLOADED, "")
        numbers = numbers_in(given, UploadForm.limits()["max_files"])
        return PhotoModelService(self.request.user).tiles(numbers)


class PhotoPage(GenericModelView):
    template_name = "photos/photo.html"
    lookup_field = "number"
    context_object_name = "photo"

    def get_queryset(self) -> QuerySet:
        return PhotoModelService(self.request.user).for_page()

    def get(self, request: HttpRequest, number: int) -> HttpResponse:
        self.object = self.get_object()
        return self.render_to_response(
            self.get_context_data(comment_form=CommentForm())
        )

    def get_context_data(self, **kwargs) -> dict:
        newest = self.request.GET.get(ORDER) == NEWEST
        photos = PhotoModelService(self.request.user)
        previous, following = photos.neighbours(self.object, newest)
        staff = self.request.user.is_staff
        return super().get_context_data(
            comments=CommentModelService.on(self.object),
            previous=previous,
            next=following,
            keep_previous=keep_toward(self.request, previous, newest),
            keep_next=keep_toward(self.request, following, newest),
            # read only for administrators, the only ones shown them
            lookalikes=Lookalikes.run(self.object) if staff else [],
            my_tags=TagModelService(self.request.user).own_on(self.object),
            close=return_to(self.request) or reverse("photos:gallery"),
            keep=keep(self.request),
            **kwargs,
        )


class CommentCreate(PhotoPage):
    http_method_names = ["post"]

    def post(self, request: HttpRequest, number: int) -> HttpResponse:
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
            reverse("photos:photo", args=[number]) + keep(request) + "#komentarai"
        )


class CommentChange:
    """A comment on a photo the member may see; another's answers 403."""

    def get_queryset(self) -> QuerySet:
        return CommentModelService(self.request.user).objects

    def get_object(self) -> Comment:
        comment = super().get_object()
        if not self.may_change(comment):
            raise PermissionDenied
        return comment

    def may_change(self, comment: Comment) -> bool:
        return comment.author_id == self.request.user.pk

    def get_success_url(self) -> str:
        return (
            reverse("photos:photo", args=[self.object.photo.number])
            + keep(self.request)
            + "#komentarai"
        )

    def get_context_data(self, **kwargs) -> dict:
        return super().get_context_data(
            back=self.get_success_url(), photo=self.object.photo, **kwargs
        )


class CommentUpdate(CommentChange, UpdateView):
    template_name = "photos/comment_edit.html"
    form_class = CommentForm
    context_object_name = "comment"

    def form_valid(self, form: CommentForm) -> HttpResponse:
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

    def get_queryset(self) -> QuerySet:
        return PhotoModelService(self.request.user).objects

    def get_form(
        self,
        data: QueryDict | None = None,
        files: MultiValueDict | None = None,
        **kwargs,
    ) -> PhotoForm:
        year = timezone.localdate().year
        stored = PhotoDetails.of(self.object)
        return super().get_form(data, files, this_year=year, stored=stored, **kwargs)

    def get_success_url(self) -> str:
        return reverse("photos:photo", args=[self.object.number]) + keep(self.request)

    def form_valid(self, form: PhotoForm) -> HttpResponse:
        PhotoDetailsEdit.run(
            self.object, form.details(), form.seen(), self.request.user
        )
        return redirect(self.get_success_url())

    def get_context_data(self, **kwargs) -> dict:
        return super().get_context_data(
            **PhotoModelService(self.request.user).names(),
            back=reverse("photos:photo", args=[self.object.number])
            + keep(self.request),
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

    def get(self, request: HttpRequest, number: int) -> HttpResponse:
        self.object = self.get_object()
        revisions = RevisionModelService.of(self.object)
        return self.render_to_response(self.get_context_data(revisions=revisions))


class Restore(StaffOnlyMixin, GenericModelView):
    lookup_field = "pk"

    def get_queryset(self) -> QuerySet:
        return RevisionModelService.of_number(self.kwargs["number"])

    def post(self, request: HttpRequest, number: int, pk: int) -> HttpResponse:
        RevisionRestore.run(self.get_object(), request.user)
        return redirect("photos:photo", number=number)


class PhotoMergeView(StaffOnlyMixin, GenericModelView):
    """A duplicate merged into the photo it copies; the lookalikes are offered."""

    template_name = "photos/merge.html"
    queryset = Photo.objects.all()
    lookup_field = "number"
    context_object_name = "photo"

    def get(self, request: HttpRequest, number: int) -> HttpResponse:
        self.object = self.get_object()
        like = Lookalikes.run(self.object)
        # the closest lookalike offered first
        offered = {"kept": like[0]} if like else {}
        form = PhotoMergeForm(photo=self.object, initial=offered)
        return self._render(form, like)

    def post(self, request: HttpRequest, number: int) -> HttpResponse:
        self.object = self.get_object()
        form = PhotoMergeForm(request.POST, photo=self.object)
        if not form.is_valid():
            response = self._render(form, Lookalikes.run(self.object))
            response.status_code = 400
            return response
        kept = form.cleaned_data["kept"]
        if not PhotoMerge.run(kept, self.object, request.user, timezone.now()):
            messages.error(request, _("One of the two photos is hidden."))
            return redirect("photos:photo_merge", number=number)
        return redirect("photos:photo", number=kept.number)

    def _render(self, form: PhotoMergeForm, like: list[int]) -> HttpResponse:
        photos = PhotoModelService(self.request.user).thumbs(like)
        return self.render_to_response(
            self.get_context_data(form=form, lookalikes=photos)
        )


class PersonPage(GenericModelView):
    template_name = "photos/person.html"
    context_object_name = "person"

    def get_queryset(self) -> QuerySet:
        return PersonModelService(self.request.user).known

    def get(self, request: HttpRequest, pk: int) -> HttpResponse:
        self.object = self.get_object()
        context = self.get_context_data(
            photos=PhotoModelService(request.user).of_person(self.object),
            eager_tiles=settings.GALLERY_EAGER_TILES,
            return_to=request.get_full_path(),
            claimed_by=PersonModelService(request.user).claimed_by(self.object),
            # shown to administrators only; its choices are read only when shown
            merge_form=PersonMergeForm(person=self.object),
        )
        return self.render_to_response(context)


class PersonClaimView(GenericModelView):
    """ "This is me": a member links themselves to a person, or undoes it."""

    def get_queryset(self) -> QuerySet:
        return PersonModelService(self.request.user).objects

    def post(self, request: HttpRequest, pk: int) -> HttpResponse:
        person = self.get_object()
        try:
            PersonClaim.run(request.user, person, undo="undo" in request.POST)
        except ClaimRefusedError:
            raise PermissionDenied from None
        return redirect("photos:person", pk=person.pk)


class PersonMergeView(StaffOnlyMixin, GenericModelView):
    queryset = Person.objects.all()

    def post(self, request: HttpRequest, pk: int) -> HttpResponse:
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

    def get_queryset(self) -> QuerySet:
        return TagModelService(self.request.user).objects

    def get_object(self) -> Tag:
        tag = super().get_object()
        person = self.request.user.person_id
        if person is None or tag.person_id != person:
            raise PermissionDenied
        return tag

    def back(self, tag: Tag) -> str:
        return reverse("photos:photo", args=[tag.photo.number]) + keep(self.request)

    def get(self, request: HttpRequest, pk: int) -> HttpResponse:
        self.object = self.get_object()
        return self.render_to_response(
            self.get_context_data(back=self.back(self.object), photo=self.object.photo)
        )

    def post(self, request: HttpRequest, pk: int) -> HttpResponse:
        tag = self.get_object()
        TagRemoval.run(tag, request.user)
        return redirect(self.back(tag))


class Media(GenericView):
    def get(self, request: HttpRequest, path: str) -> HttpResponse:
        allowed = MediaAccess.allows(request.user, path)
        if not allowed or not default_storage.exists(path):
            raise Http404

        media = MediaFile(path)
        content_type = media.content_type
        if settings.MEDIA_ACCEL_PREFIX:
            response = HttpResponse(content_type=content_type)
            response["X-Accel-Redirect"] = settings.MEDIA_ACCEL_PREFIX + path
        else:
            response = FileResponse(
                default_storage.open(path, "rb"), content_type=content_type
            )
        response["Cache-Control"] = f"private, max-age={settings.MEDIA_MAX_AGE}"
        if media.download_name:
            response["Content-Disposition"] = content_disposition_header(
                as_attachment=True, filename=media.download_name
            )
        return response


class Review(StaffOnlyMixin, GenericView):
    template_name = "photos/review.html"
    form_class = ArchiveUploadForm

    def get(self, request: HttpRequest) -> HttpResponse:
        return self._render(self.get_form())

    def post(self, request: HttpRequest) -> HttpResponse:
        form = self.get_form(data=request.POST, files=request.FILES)
        if not form.is_valid():
            return self._render(form)

        try:
            report = ArchiveUpload.run(form.cleaned_data["archive"], timezone.now())
        except (UploadError, ArchiveError) as e:
            messages.error(request, str(e))
            return redirect("photos:review")

        messages.success(request, report.summary())
        for notice in report.notices():
            messages.warning(request, notice)
        for error in report.errors:
            messages.warning(request, error)
        return redirect("photos:review")

    def _render(self, form: ArchiveUploadForm) -> HttpResponse:
        batches = BatchModelService.with_counts()
        return self.render_to_response(
            self.get_context_data(form=form, batches=batches)
        )


class BatchReview(StaffOnlyMixin, GenericModelView):
    template_name = "photos/batch.html"
    queryset = Batch.objects.all()
    lookup_field = "number"
    context_object_name = "batch"

    def get(self, request: HttpRequest, number: int) -> HttpResponse:
        self.object = self.get_object()
        context = self.get_context_data(photos=self.object.photos.all())
        return self.render_to_response(context)


class BatchPublish(StaffOnlyMixin, GenericModelView):
    queryset = Batch.objects.all()
    lookup_field = "number"

    def post(self, request: HttpRequest, number: int) -> HttpResponse:
        BatchPublication.run(self.get_object(), timezone.now())
        return redirect("photos:batch", number=number)


class PhotoToggle(StaffOnlyMixin, GenericModelView):
    queryset = Photo.objects.select_related("batch")
    lookup_field = "number"

    def post(self, request: HttpRequest, number: int) -> HttpResponse:
        item = self.get_object()
        PhotoVisibility.run(item, timezone.now())
        return redirect("photos:batch", number=item.batch.number)
