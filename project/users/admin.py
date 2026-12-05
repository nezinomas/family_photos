from django.contrib import admin
from django.contrib.auth.admin import UserAdmin

from .models import Invite, User

admin.site.register(User, UserAdmin)


@admin.register(Invite)
class InviteAdmin(admin.ModelAdmin):
    list_display = ["name", "created_by", "created_at", "accepted_by"]
