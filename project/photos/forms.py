import re
import unicodedata

from django import forms
from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.utils.translation import gettext_lazy as _

from .models import FIRST_PHOTO_YEAR, Collection, Comment, Person, Photo, Place, Tag
from .services.images import Derived
from .services.photo_file import NotAPhotoError, read
from .services.upload_pairing import FilePairing

UNDATED = "be-datos"
NEWEST = "naujausios"
MB = 1024 * 1024
SEARCH_LENGTH = Place._meta.get_field("name").max_length


def clean_name(text: str) -> str:
    # composed letters, so a pasted "O" + accent is the same name as a typed "Ó"
    return unicodedata.normalize("NFC", re.sub(r"\s+", " ", text).strip())


class TagRowForm(forms.Form):
    name = forms.CharField(
        label=_("Name"),
        max_length=Person._meta.get_field("name").max_length,
        required=False,
        widget=forms.TextInput(attrs={"list": "people", "autocomplete": "off"}),
    )
    position_note = forms.CharField(
        label=_("Where in the photo"),
        max_length=Tag._meta.get_field("position_note").max_length,
        required=False,
        widget=forms.TextInput(attrs={"placeholder": _("e.g. third from the left")}),
    )

    def clean_name(self):
        return clean_name(self.cleaned_data["name"])

    def clean_position_note(self):
        return clean_name(self.cleaned_data["position_note"])

    def clean(self):
        data = super().clean()
        if data.get("position_note") and not data.get("name"):
            self.add_error("name", _("Write who is there too."))
        return data


# one empty row under the tags; tag_rows.js adds more for the people not yet named
TagRows = forms.formset_factory(TagRowForm, extra=1)


class CollectionRowForm(forms.Form):
    name = forms.CharField(
        label=_("Collection"),
        max_length=Collection._meta.get_field("name").max_length,
        required=False,
        widget=forms.TextInput(
            attrs={
                "list": "collections",
                "autocomplete": "off",
                "placeholder": _("e.g. Mum's classmates"),
            }
        ),
    )

    def clean_name(self):
        return clean_name(self.cleaned_data["name"])


# the same rows as the people's, so tag_rows.js adds and strikes them out too
CollectionRows = forms.formset_factory(CollectionRowForm, extra=1)
COLLECTIONS = "collections"
TAGS = "tags"


class PhotoForm(forms.ModelForm):
    place_name = forms.CharField(
        label=_("Place"),
        max_length=Place._meta.get_field("name").max_length,
        required=False,
        widget=forms.TextInput(attrs={"list": "places", "autocomplete": "off"}),
    )

    class Meta:
        model = Photo
        fields = ["year", "year_precision", "description"]
        widgets = {"description": forms.Textarea(attrs={"rows": 4})}

    field_order = ["year", "year_precision", "place_name", "description"]

    def __init__(self, *args, this_year: int, **kwargs):
        super().__init__(*args, **kwargs)
        # the clock is read by the view, where the request starts
        self.this_year = this_year
        # an older form or a cleared year sends none: an exact year
        self.fields["year_precision"].required = False
        photo = self.instance
        if photo.place_id:
            self.initial["place_name"] = photo.place.name
        # the rows' starting values only for the page: a sent row compared with
        # values saved since would count as unchanged and be skipped
        tags = list(photo.tags.select_related("person"))
        self.tags_before = [tag.person.name for tag in tags]
        self.tags = TagRows(
            self.data or None,
            prefix=TAGS,
            initial=None
            if self.is_bound
            else [
                {"name": tag.person.name, "position_note": tag.position_note}
                for tag in tags
            ],
        )
        # a form sent without the rows (opened before they existed) leaves the
        # photo's collections as they are
        sent = f"{COLLECTIONS}-TOTAL_FORMS" in self.data
        self.collections_before = [c.name for c in photo.collections.all()]
        self.collection_rows = CollectionRows(
            self.data if sent else None,
            prefix=COLLECTIONS,
            initial=None
            if self.is_bound
            else [{"name": name} for name in self.collections_before],
        )

    def is_valid(self):
        rows = self.collection_rows
        return (
            super().is_valid()
            & self.tags.is_valid()
            & (not rows.is_bound or rows.is_valid())
        )

    def clean_year(self):
        year = self.cleaned_data["year"]
        last = self.this_year
        if year is not None and not FIRST_PHOTO_YEAR <= year <= last:
            raise forms.ValidationError(
                _("Year must be between %(first)s and %(last)s."),
                params={"first": FIRST_PHOTO_YEAR, "last": last},
            )
        return year

    def clean(self):
        data = super().clean()
        year = data.get("year")
        precision = data.get("year_precision") or Photo.YearPrecision.EXACT
        if year is None:
            precision = Photo.YearPrecision.EXACT
        elif precision == Photo.YearPrecision.DECADE:
            # a decade is stored as its first year: 1965 → the 1960s
            data["year"] = year // 10 * 10
            if data["year"] < FIRST_PHOTO_YEAR:
                self.add_error(
                    "year_precision", _("The first photos were taken after 1839.")
                )
        data["year_precision"] = precision
        return data

    def clean_place_name(self):
        return clean_name(self.cleaned_data["place_name"])

    def tagged(self) -> dict[Person, str]:
        """Each person once with a position note; the first row naming them wins."""
        rows = self.tags.cleaned_data
        return Tag.notes_by_person(
            [(row["name"], row["position_note"]) for row in rows if row.get("name")]
        )

    @transaction.atomic
    def save(self, commit=True):
        photo = super().save(commit=False)
        photo.place = Place.objects.one(self.cleaned_data["place_name"])
        # only what the form edits: an administrator may hide the photo meanwhile
        photo.save(update_fields=Photo.DETAIL_FIELDS)

        self._retag(photo)
        if self.collection_rows.is_bound:
            self._recollect(photo)
        return photo

    def _retag(self, photo: Photo):
        """Only people this member struck out since the form opened lose their
        tag: one another member added meanwhile stays."""
        notes = self.tagged()
        opened = self.data.getlist(f"{TAGS}_before")
        photo.tags.filter(person__name__in=opened).exclude(person__in=notes).delete()
        photo.tag(notes)

    def _recollect(self, photo: Photo):
        """Only what this member added or struck out since the form opened: a
        collection another member added meanwhile stays."""
        rows = self.collection_rows.cleaned_data
        kept = set(
            Collection.objects.named([row["name"] for row in rows if row.get("name")])
        )
        opened = set(
            Collection.objects.filter(
                name__in=self.data.getlist(f"{COLLECTIONS}_before")
            )
        )
        photo.collections.remove(*(opened - kept))
        photo.collections.add(*kept)


class CommentForm(forms.ModelForm):
    class Meta:
        model = Comment
        fields = ["text"]
        widgets = {"text": forms.Textarea(attrs={"rows": 3})}


class PersonMergeForm(forms.Form):
    other = forms.ModelChoiceField(
        Person.objects.all(),
        label=_("The same person, written differently"),
        help_text=_("Their tags move here and the name is removed."),
    )

    def __init__(self, *args, person, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["other"].queryset = Person.objects.exclude(pk=person.pk)


class PhotoMergeForm(forms.Form):
    kept = forms.IntegerField(
        label=_("Merge into"),
        min_value=1,
        help_text=_(
            "The number of the photo to keep. Tags, comments and history move "
            "there, and this photo is hidden."
        ),
    )

    def __init__(self, *args, photo, **kwargs):
        super().__init__(*args, **kwargs)
        self.photo = photo

    def clean_kept(self):
        others = Photo.objects.not_hidden()
        if self.photo.published:
            # members' tags and comments must not move out of their sight
            others = Photo.objects.shown()
        others = others.exclude(pk=self.photo.pk)
        kept = others.filter(number=self.cleaned_data["kept"]).first()
        if kept is None:
            raise forms.ValidationError(
                _("Give the number of another photo members can see.")
            )
        return kept


class ArchiveUploadForm(forms.Form):
    archive = forms.FileField(label=_("Archive zip file"))


class GalleryFilterForm(forms.Form):
    decade = forms.CharField(required=False)
    person = forms.ModelChoiceField(Person.objects.all(), required=False)
    place = forms.ModelChoiceField(Place.objects.all(), required=False)
    rinkinys = forms.ModelChoiceField(Collection.objects.all(), required=False)
    paieska = forms.CharField(required=False)
    uzrasas = forms.BooleanField(required=False)

    def clean_decade(self):
        decade = self.cleaned_data["decade"]
        if decade == UNDATED or re.fullmatch(r"\d{3}0", decade):
            return decade
        return ""

    def filter(self, photos):
        if not self.is_valid():
            return photos

        data = self.cleaned_data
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


class MultipleFileInput(forms.FileInput):
    allow_multiple_selected = True


class MultipleFileField(forms.FileField):
    """Every file chosen or dropped at once, as a list (Django's own recipe)."""

    def __init__(self, *args, **kwargs):
        kwargs.setdefault("widget", MultipleFileInput())
        super().__init__(*args, **kwargs)

    def clean(self, data, initial=None):
        # each file is checked in UploadForm._read, so every wrong one is named
        if isinstance(data, list | tuple):
            return [file for file in data if file]
        return [data] if data else []


SIDES = ("front", "back")
PHOTO_FILES = "image/jpeg,.jpg,.jpeg,.heic,.heif"


class UploadForm(forms.Form):
    """Files dropped or chosen together, paired by name (FilePairing), or a front
    and a back chosen one by one, which works without scripts and with a phone's
    IMG_1234 names. `photos` is each photo's sides, read: a front, and a back
    where there is one."""

    files = MultipleFileField(
        label=_("Photos"),
        required=False,
        widget=MultipleFileInput(attrs={"accept": PHOTO_FILES, "data-drop-input": ""}),
    )
    front = forms.FileField(
        label=_("Front of the photo"),
        required=False,
        widget=forms.FileInput(attrs={"accept": PHOTO_FILES}),
    )
    back = forms.FileField(
        label=_("Back of the photo, if something is written on it"),
        required=False,
        widget=forms.FileInput(attrs={"accept": PHOTO_FILES}),
    )
    phone = forms.BooleanField(label=_("Taken with a phone"), required=False)

    @staticmethod
    def limits() -> dict[str, int]:
        """What the form takes, from the settings; the drop zone checks the same
        before sending (upload_drop.js). Each file is read into memory with its
        copies before any is saved; nginx on /ikelti/ must let the total through."""
        return {
            "max_files": settings.UPLOAD_MAX_FILES,
            "max_mb": settings.PHOTO_MAX_MB,
            "max_bytes": settings.PHOTO_MAX_MB * MB,
            "max_total_mb": settings.UPLOAD_MAX_TOTAL_MB,
            "max_total": settings.UPLOAD_MAX_TOTAL_MB * MB,
        }

    def clean_files(self):
        files = self.cleaned_data["files"]
        limits = self.limits()
        if len(files) > limits["max_files"]:
            raise forms.ValidationError(
                _("At most %(count)s files at once; upload the rest after these."),
                params={"count": limits["max_files"]},
            )
        if sum(file.size for file in files) > limits["max_total"]:
            raise forms.ValidationError(
                _(
                    "Together the files are larger than %(size)s MB; upload some "
                    "now and the rest after."
                ),
                params={"size": limits["max_total_mb"]},
            )
        pairs, wrong = FilePairing.run([file.name for file in files])
        errors = [f"{files[i].name}: {wrong[i]}" for i in sorted(wrong)]
        photos = [
            self._read_sides({side: files[i] for side, i in pair.items()}, errors)
            for pair in pairs
        ]
        if errors:
            # every wrong file at once, by its name, so all can be fixed together
            raise forms.ValidationError(errors)
        return photos

    @classmethod
    def _read_sides(cls, uploads: dict, errors: list[str]) -> dict[str, Derived]:
        """Each side read; one that is not a photo is named in `errors` instead."""
        sides = {}
        for side, upload in uploads.items():
            try:
                sides[side] = cls._read(upload)
            except forms.ValidationError as e:
                errors.append(f"{upload.name}: {e.messages[0]}")
        return sides

    def clean_front(self):
        upload = self.cleaned_data["front"]
        return self._read(upload) if upload else None

    def clean_back(self):
        upload = self.cleaned_data["back"]
        return self._read(upload) if upload else None

    def clean(self):
        data = super().clean()
        if self.errors:
            return data
        photos = list(data["files"])
        if data["front"]:
            photos.append({side: data[side] for side in SIDES if data[side]})
        elif data["back"]:
            self.add_error("front", _("Choose the front too."))
        elif not photos:
            raise forms.ValidationError(_("Choose at least one photo."))
        data["photos"] = photos
        return data

    @classmethod
    def _read(cls, upload):
        # the size before anything is read, so a big file costs nothing more
        limits = cls.limits()
        if upload.size > limits["max_bytes"]:
            raise forms.ValidationError(
                _("File is larger than %(size)s MB."),
                params={"size": limits["max_mb"]},
            )
        try:
            return read(upload.read())
        except NotAPhotoError as e:
            raise forms.ValidationError(_("This is not a photo file.")) from e
