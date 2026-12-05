from django.contrib import admin

from .models import Batch, Comment, Person, Photo, Place


@admin.register(Photo)
class PhotoAdmin(admin.ModelAdmin):
    list_display = ["label", "batch", "status", "year", "place", "published"]
    list_filter = ["published", "status"]
    search_fields = ["number", "transcription", "notes"]
    autocomplete_fields = ["people", "place"]


@admin.register(Person)
class PersonAdmin(admin.ModelAdmin):
    search_fields = ["name"]


@admin.register(Place)
class PlaceAdmin(admin.ModelAdmin):
    search_fields = ["name"]


@admin.register(Comment)
class CommentAdmin(admin.ModelAdmin):
    list_display = ["photo", "author", "created_at"]


admin.site.register(Batch)
