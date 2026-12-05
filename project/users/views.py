from django.contrib.auth import login
from django.contrib.auth import views as auth_views
from django.contrib.auth.mixins import UserPassesTestMixin
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views import View

from .forms import InviteForm, SignupForm
from .models import Invite


class StaffOnlyMixin(UserPassesTestMixin):
    def test_func(self):
        return self.request.user.is_staff


class Login(auth_views.LoginView):
    template_name = "users/login.html"
    redirect_authenticated_user = True


class Logout(auth_views.LogoutView):
    pass


class Invites(StaffOnlyMixin, View):
    template_name = "users/invites.html"

    def get(self, request):
        return self._render(InviteForm())

    def post(self, request):
        form = InviteForm(request.POST)
        if not form.is_valid():
            return self._render(form)

        form.instance.created_by = request.user
        form.save()
        return redirect("users:invites")

    def _render(self, form):
        invites = Invite.objects.select_related("accepted_by")
        links = [
            (
                invite,
                self.request.build_absolute_uri(
                    reverse("users:invite_signup", args=[invite.token])
                ),
            )
            for invite in invites
        ]
        context = {"form": form, "links": links, "now": timezone.now()}
        return render(self.request, self.template_name, context)


class InviteSignup(View):
    template_name = "users/invite_signup.html"

    def get(self, request, token):
        invite = get_object_or_404(Invite, token=token)
        if not invite.is_open(timezone.now()):
            return self._closed()

        return render(request, self.template_name, {"form": SignupForm()})

    def post(self, request, token):
        invite = get_object_or_404(Invite, token=token)
        if not invite.is_open(timezone.now()):
            return self._closed()

        form = SignupForm(request.POST)
        if not form.is_valid():
            return render(request, self.template_name, {"form": form})

        with transaction.atomic():
            user = form.save()
            invite.accepted_by = user
            invite.save(update_fields=["accepted_by"])

        login(request, user, backend="django.contrib.auth.backends.ModelBackend")
        return redirect("photos:gallery")

    def _closed(self):
        return render(self.request, "users/invite_closed.html", status=410)
