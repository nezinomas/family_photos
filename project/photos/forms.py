import re
from datetime import date

from django import forms
from django.db import transaction
from django.utils.translation import gettext_lazy as _

from .models import Comment, Person, Photo, Place
from .services.archive_import import FIRST_PHOTO_YEAR

UNDATED = "be-datos"


def clean_name(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


class PhotoForm(forms.ModelForm):
    place_name = forms.CharField(
        label=_("Place"),
        max_length=Place._meta.get_field("name").max_length,
        required=False,
        widget=forms.TextInput(attrs={"list": "places", "autocomplete": "off"}),
    )
    people_names = forms.CharField(
        label=_("People"),
        required=False,
        help_text=_("Names separated by commas."),
    )

    class Meta:
        model = Photo
        fields = ["year", "year_approximate", "transcription"]

    field_order = [
        "year",
        "year_approximate",
        "place_name",
        "people_names",
        "transcription",
    ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        photo = self.instance
        if photo.place_id:
            self.initial["place_name"] = photo.place.name
        self.initial["people_names"] = ", ".join(p.name for p in photo.people.all())

    def clean_year(self):
        year = self.cleaned_data["year"]
        last = date.today().year
        if year is not None and not FIRST_PHOTO_YEAR <= year <= last:
            raise forms.ValidationError(
                _("Year must be between %(first)s and %(last)s."),
                params={"first": FIRST_PHOTO_YEAR, "last": last},
            )
        return year

    def clean_place_name(self):
        return clean_name(self.cleaned_data["place_name"])

    def clean_people_names(self):
        names = [clean_name(n) for n in self.cleaned_data["people_names"].split(",")]
        limit = Person._meta.get_field("name").max_length
        too_long = [n for n in names if len(n) > limit]
        if too_long:
            raise forms.ValidationError(
                _("Name too long: %(name)s"), params={"name": too_long[0]}
            )
        unique = {n.casefold(): n for n in reversed(names) if n}
        return list(reversed(unique.values()))

    @transaction.atomic
    def save(self, commit=True):
        photo = super().save(commit=False)
        place = self.cleaned_data["place_name"]
        photo.place = Place.objects.named([place])[0] if place else None
        photo.save()
        photo.people.set(Person.objects.named(self.cleaned_data["people_names"]))
        return photo


class CommentForm(forms.ModelForm):
    class Meta:
        model = Comment
        fields = ["text"]
        widgets = {"text": forms.Textarea(attrs={"rows": 3})}


class ArchiveUploadForm(forms.Form):
    archive = forms.FileField(label=_("Archive zip file"))


class GalleryFilterForm(forms.Form):
    decade = forms.CharField(required=False)
    person = forms.ModelChoiceField(Person.objects.all(), required=False)
    place = forms.ModelChoiceField(Place.objects.all(), required=False)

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
        return photos
