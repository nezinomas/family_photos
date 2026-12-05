import mimetypes
import tempfile
from pathlib import Path, PurePosixPath

from django.conf import settings
from django.contrib import messages
from django.core.files.storage import default_storage
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views import View
from django.views.decorators.http import require_POST

from ..users.views import StaffOnlyMixin
from .forms import (
    UNDATED,
    ArchiveUploadForm,
    CommentForm,
    GalleryFilterForm,
    PhotoForm,
)
from .models import Batch, Person, Photo, Place
from .services.archive_import import ArchiveError, ArchiveImport
from .services.archive_upload import UploadError, extract_archive

PAGE_SIZE = 60
MEDIA_MAX_AGE = 24 * 60 * 60


def gallery(request):
    visible = Photo.objects.visible_to(request.user)
    filters = GalleryFilterForm(request.GET)
    photos = filters.filter(visible).only(
        "number",
        "front_thumb",
        "back_thumb",
        "web_width",
        "web_height",
        "year",
        "year_approximate",
    )
    page = Paginator(photos, PAGE_SIZE).get_page(request.GET.get("page"))
    query = request.GET.copy()
    query.pop("page", None)

    context = {
        "page": page,
        "filters": filters,
        "decades": _decades(visible),
        "undated": UNDATED,
        "people": Person.objects.filter(photos__in=visible).distinct(),
        "places": Place.objects.filter(photos__in=visible).distinct(),
        "query": query.urlencode(),
    }
    return render(request, "photos/gallery.html", context)


def _decades(photos) -> list[int]:
    years = photos.exclude(year__isnull=True).values_list("year", flat=True)
    return sorted({year // 10 * 10 for year in years})


def photo(request, number):
    visible = Photo.objects.visible_to(request.user)
    item = get_object_or_404(
        visible.select_related("place").prefetch_related("people"), number=number
    )
    return _render_photo(request, item, CommentForm())


def _render_photo(request, item, comment_form, status=200):
    visible = Photo.objects.visible_to(request.user)
    context = {
        "photo": item,
        "comments": item.comments.select_related("author"),
        "comment_form": comment_form,
        "previous": visible.filter(number__lt=item.number).order_by("-number").first(),
        "next": visible.filter(number__gt=item.number).first(),
    }
    return render(request, "photos/photo.html", context, status=status)


class PhotoEdit(View):
    template_name = "photos/photo_edit.html"

    def get(self, request, number):
        item = self._photo(number)
        return render(
            request, self.template_name, self._context(PhotoForm(instance=item))
        )

    def post(self, request, number):
        form = PhotoForm(request.POST, instance=self._photo(number))
        if not form.is_valid():
            return render(request, self.template_name, self._context(form))

        form.save()
        return redirect("photos:photo", number=number)

    def _photo(self, number):
        visible = Photo.objects.visible_to(self.request.user)
        return get_object_or_404(visible, number=number)

    @staticmethod
    def _context(form):
        return {
            "form": form,
            "photo": form.instance,
            "people": Person.objects.values_list("name", flat=True),
            "places": Place.objects.values_list("name", flat=True),
        }


@require_POST
def comment(request, number):
    item = get_object_or_404(Photo.objects.visible_to(request.user), number=number)
    form = CommentForm(request.POST)
    if not form.is_valid():
        return _render_photo(request, item, form, status=400)

    form.instance.photo = item
    form.instance.author = request.user
    form.save()
    return redirect(reverse("photos:photo", args=[number]) + "#komentarai")


def media(request, path):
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
    return response


def _may_see(user, path: str) -> bool:
    parts = PurePosixPath(path).parts
    if len(parts) < 3 or ".." in parts:
        return False
    if parts[0] == "batches":
        return user.is_staff
    if parts[0] != "photos" or not parts[1].isdigit():
        return False
    return Photo.objects.visible_to(user).filter(number=int(parts[1])).exists()


class Review(StaffOnlyMixin, View):
    template_name = "photos/review.html"

    def get(self, request):
        return self._render(ArchiveUploadForm())

    def post(self, request):
        form = ArchiveUploadForm(request.POST, request.FILES)
        if not form.is_valid():
            return self._render(form)

        with tempfile.TemporaryDirectory() as folder:
            try:
                root = extract_archive(form.cleaned_data["archive"], Path(folder))
                report = ArchiveImport.run(root)
            except (UploadError, ArchiveError) as e:
                messages.error(request, str(e))
                return redirect("photos:review")

        messages.success(request, report.summary())
        for error in report.errors:
            messages.warning(request, error)
        return redirect("photos:review")

    def _render(self, form):
        batches = Batch.objects.order_by("-number").annotate(
            total=Count("photos"),
            hidden=Count("photos", filter=Q(photos__published=False)),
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
        return render(
            self.request, self.template_name, {"form": form, "batches": batches}
        )


class BatchReview(StaffOnlyMixin, View):
    def get(self, request, number):
        batch = get_object_or_404(Batch, number=number)
        context = {"batch": batch, "photos": batch.photos.all()}
        return render(request, "photos/batch.html", context)


class BatchPublish(StaffOnlyMixin, View):
    def post(self, request, number):
        batch = get_object_or_404(Batch, number=number)
        batch.photos.update(published=True)
        return redirect("photos:batch", number=number)


class PhotoToggle(StaffOnlyMixin, View):
    def post(self, request, number):
        item = get_object_or_404(Photo.objects.select_related("batch"), number=number)
        item.published = not item.published
        item.save(update_fields=["published"])
        return redirect("photos:batch", number=item.batch.number)
