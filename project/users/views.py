from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth import views as auth_views
from django.contrib.auth.mixins import UserPassesTestMixin
from django.db import transaction
from django.shortcuts import redirect
from django.template.response import TemplateResponse
from django.urls import reverse
from django.utils import timezone
from vanilla import GenericModelView, GenericView

from .forms import InviteForm, SignupForm
from .members import MemberChange, MemberChangeRefusedError
from .models import Invite, User


class StaffOnlyMixin(UserPassesTestMixin):
    def test_func(self):
        return self.request.user.is_staff


class Login(auth_views.LoginView):
    template_name = "users/login.html"
    redirect_authenticated_user = True


class Logout(auth_views.LogoutView):
    pass


class Invites(StaffOnlyMixin, GenericView):
    template_name = "users/invites.html"
    form_class = InviteForm

    def get(self, request):
        return self._render(self.get_form())

    def post(self, request):
        form = self.get_form(data=request.POST)
        if not form.is_valid():
            return self._render(form)

        form.instance.created_by = request.user
        form.save()
        return redirect("users:invites")

    def _render(self, form):
        invites = Invite.objects.select_related("accepted_by")
        now = timezone.now()
        links = [
            (
                invite,
                self.request.build_absolute_uri(
                    reverse("users:invite_signup", args=[invite.token])
                ),
                invite.is_open(now),
            )
            for invite in invites
        ]
        context = self.get_context_data(form=form, links=links)
        return self.render_to_response(context)


class InviteSignup(GenericModelView):
    template_name = "users/invite_signup.html"
    form_class = SignupForm
    queryset = Invite.objects.all()
    lookup_field = "token"

    def get(self, request, token):
        invite = self.object = self.get_object()
        if not invite.is_open(timezone.now()):
            return self._closed()

        return self.render_to_response(self.get_context_data(form=self.get_form()))

    def post(self, request, token):
        invite = self.object = self.get_object()
        if not invite.is_open(timezone.now()):
            return self._closed()

        form = self.get_form(data=request.POST)
        if not form.is_valid():
            return self.render_to_response(self.get_context_data(form=form))

        with transaction.atomic():
            # a revoke or a second signup on the same token may have landed meanwhile
            invite = self.object = Invite.objects.select_for_update().get(pk=invite.pk)
            if not invite.is_open(timezone.now()):
                return self._closed()
            user = form.save()
            invite.accepted_by = user
            invite.save(update_fields=["accepted_by"])

        login(request, user, backend="django.contrib.auth.backends.ModelBackend")
        return redirect("photos:gallery")

    def _closed(self):
        invite = self.object
        return TemplateResponse(
            self.request,
            "users/invite_closed.html",
            {"revoked": invite.revoked_at is not None},
            status=410,
        )


class InviteRevoke(StaffOnlyMixin, GenericModelView):
    queryset = Invite.objects.all()

    def post(self, request, pk):
        with transaction.atomic():
            invite = (
                self.get_queryset().select_for_update().get(pk=self.get_object().pk)
            )
            if invite.is_open(timezone.now()):
                invite.revoked_at = timezone.now()
                invite.save(update_fields=["revoked_at"])
        return redirect("users:invites")


class Members(StaffOnlyMixin, GenericView):
    template_name = "users/members.html"

    def get(self, request):
        members = User.objects.order_by("-is_active", "-is_staff", "username")
        return self.render_to_response(self.get_context_data(members=members))


class MemberAction(StaffOnlyMixin, GenericModelView):
    # a deactivated account stays as it is: no action reaches it
    queryset = User.objects.filter(is_active=True)
    action = ""

    def post(self, request, pk):
        try:
            MemberChange.apply(request.user, self.get_object(), self.action)
        except MemberChangeRefusedError as e:
            messages.error(request, str(e))
        return redirect("users:members")
