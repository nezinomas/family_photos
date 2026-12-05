from django.conf import settings
from django.db import models
from django.db.models.functions import Lower
from django.utils import timezone


class NameQuerySet(models.QuerySet):
    def named(self, names: list[str]) -> list:
        """Rows for these names, made when missing; a name matches in any case."""
        rows = []
        for name in names:
            row = self.filter(name__iexact=name).first()
            rows.append(row or self.create(name=name))
        return rows


class Person(models.Model):
    name = models.CharField("Vardas", max_length=120)

    objects = NameQuerySet.as_manager()

    class Meta:
        ordering = ["name"]
        verbose_name = "Asmuo"
        verbose_name_plural = "Asmenys"
        constraints = [
            models.UniqueConstraint(Lower("name"), name="person_name_unique")
        ]

    def __str__(self):
        return self.name


class Place(models.Model):
    name = models.CharField("Vieta", max_length=160)

    objects = NameQuerySet.as_manager()

    class Meta:
        ordering = ["name"]
        verbose_name = "Vieta"
        verbose_name_plural = "Vietos"
        constraints = [models.UniqueConstraint(Lower("name"), name="place_name_unique")]

    def __str__(self):
        return self.name


class Batch(models.Model):
    number = models.PositiveIntegerField(unique=True)
    with_backs = models.BooleanField()
    scanned_at = models.DateTimeField()
    imported_at = models.DateTimeField(default=timezone.now)
    front_preview = models.ImageField(blank=True)
    back_preview = models.ImageField(blank=True)

    class Meta:
        ordering = ["-number"]
        verbose_name = "Skenavimo partija"
        verbose_name_plural = "Skenavimo partijos"

    def __str__(self):
        return f"{self.number:04d}"


class PhotoQuerySet(models.QuerySet):
    def visible_to(self, user):
        if user.is_staff:
            return self
        return self.filter(published=True)


class Photo(models.Model):
    class Status(models.TextChoices):
        OK = "ok", "Gerai"
        FRONT_ONLY = "front only", "Tik priekis"
        BACK_MISSING = "back missing", "Trūksta nugarėlės"
        BACK_WITHOUT_FRONT = "back without front", "Nugarėlė be priekio"

    number = models.PositiveIntegerField(unique=True)
    batch = models.ForeignKey(Batch, on_delete=models.PROTECT, related_name="photos")
    status = models.CharField(max_length=20, choices=Status.choices)
    front = models.ImageField(blank=True)
    front_web = models.ImageField(blank=True)
    front_thumb = models.ImageField(blank=True)
    back = models.ImageField(blank=True)
    back_web = models.ImageField(blank=True)
    back_thumb = models.ImageField(blank=True)
    web_width = models.PositiveIntegerField(default=0)
    web_height = models.PositiveIntegerField(default=0)
    width_cm = models.FloatField(default=0.0)
    height_cm = models.FloatField(default=0.0)
    # NULL is an undated photo, a real state the gallery filters on
    year = models.PositiveSmallIntegerField("Metai", null=True, blank=True)
    year_approximate = models.BooleanField("Apytiksliai", default=False)
    # NULL is an unknown place
    place = models.ForeignKey(
        Place,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="photos",
    )
    people = models.ManyToManyField(Person, blank=True, related_name="photos")
    transcription = models.TextField("Užrašas nugarėlėje", blank=True)
    notes = models.TextField("Pastabos iš skenavimo", blank=True)
    published = models.BooleanField("Rodoma", default=False)

    objects = PhotoQuerySet.as_manager()

    class Meta:
        ordering = ["number"]
        verbose_name = "Nuotrauka"
        verbose_name_plural = "Nuotraukos"

    def __str__(self):
        return self.label

    @property
    def label(self) -> str:
        return f"{self.number:04d}"

    @property
    def cover_thumb(self):
        return self.front_thumb or self.back_thumb

    @property
    def cover_web(self):
        return self.front_web or self.back_web

    @property
    def flips(self) -> bool:
        return bool(self.front_web and self.back_web)

    @property
    def year_label(self) -> str:
        if self.year is None:
            return "Be datos"
        if self.year_approximate:
            return f"apie {self.year}"
        return str(self.year)


class Comment(models.Model):
    photo = models.ForeignKey(Photo, on_delete=models.CASCADE, related_name="comments")
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="comments"
    )
    text = models.TextField("Komentaras", max_length=4000)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["created_at"]
        verbose_name = "Komentaras"
        verbose_name_plural = "Komentarai"

    def __str__(self):
        return f"{self.photo} · {self.author}"
