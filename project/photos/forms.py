import re
import unicodedata
from datetime import date

from django import forms
from django.db import transaction
from django.db.models import Q
from django.utils.translation import gettext_lazy as _

from .models import Comment, Person, Photo, Place, Tag
from .services.archive_import import FIRST_PHOTO_YEAR
from .services.photo_upload import MAX_BYTES, NotAPhotoError, read

UNDATED = "be-datos"
NEWEST = "naujausios"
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

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # an older form or a cleared year sends none: an exact year
        self.fields["year_precision"].required = False
        photo = self.instance
        if photo.place_id:
            self.initial["place_name"] = photo.place.name
        self.tags = TagRows(
            self.data or None,
            prefix="tags",
            initial=[
                {"name": tag.person.name, "position_note": tag.position_note}
                for tag in photo.tags.select_related("person")
            ],
        )

    def is_valid(self):
        return super().is_valid() & self.tags.is_valid()

    def clean_year(self):
        year = self.cleaned_data["year"]
        last = date.today().year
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
        rows = [row for row in self.tags.cleaned_data if row.get("name")]
        people = Person.objects.named([row["name"] for row in rows])
        notes = {}
        for person, row in zip(people, rows, strict=True):
            notes.setdefault(person, row["position_note"])
        return notes

    @transaction.atomic
    def save(self, commit=True):
        photo = super().save(commit=False)
        place = self.cleaned_data["place_name"]
        photo.place = Place.objects.named([place])[0] if place else None
        # only what the form edits: an administrator may hide the photo meanwhile
        photo.save(update_fields=["year", "year_precision", "description", "place"])

        photo.retag(self.tagged())
        return photo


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
        others = Photo.objects.exclude(pk=self.photo.pk).filter(hidden_at__isnull=True)
        if self.photo.published:
            # members' tags and comments must not move out of their sight
            others = others.filter(published=True)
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
        if data["uzrasas"]:
            photos = photos.exclude(back_thumb="")
        # no name is longer than a place's; a longer search is cut, not refused
        if words := clean_name(data["paieska"])[:SEARCH_LENGTH]:
            # subqueries, so a photo with two matching people or comments is
            # listed once
            people = Tag.objects.filter(person__name__icontains=words)
            comments = Comment.objects.filter(text__icontains=words)
            photos = photos.filter(
                Q(place__name__icontains=words)
                | Q(description__icontains=words)
                | Q(pk__in=people.values("photo"))
                | Q(pk__in=comments.values("photo"))
            )
        return photos


class UploadForm(forms.Form):
    front = forms.FileField(
        label=_("Front of the photo"),
        widget=forms.FileInput(attrs={"accept": "image/jpeg,.heic,.heif"}),
    )
    back = forms.FileField(
        label=_("Back of the photo, if something is written on it"),
        required=False,
        widget=forms.FileInput(attrs={"accept": "image/jpeg,.heic,.heif"}),
    )
    phone = forms.BooleanField(label=_("Taken with a phone"), required=False)

    def clean_front(self):
        return self._read(self.cleaned_data["front"])

    def clean_back(self):
        upload = self.cleaned_data["back"]
        return self._read(upload) if upload else None

    @staticmethod
    def _read(upload):
        # the size before anything is read, so a big file costs nothing more
        if upload.size > MAX_BYTES:
            raise forms.ValidationError(_("File is larger than 7 MB."))
        try:
            return read(upload.read())
        except NotAPhotoError as e:
            raise forms.ValidationError(_("This is not a photo file.")) from e
