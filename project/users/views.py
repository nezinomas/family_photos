import time

from django import forms
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth import views as auth_views
from django.contrib.auth.forms import SetPasswordForm
from django.db.models import QuerySet
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect
from django.template.response import TemplateResponse
from django.urls import reverse, reverse_lazy
from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from vanilla import GenericModelView, GenericView

from ..config.site import site_url
from .forms import DigestForm, InviteForm, ProfileForm, SignupForm
from .mixins import StaffOnlyMixin
from .models import Invite, User
from .services.digest_choice import DigestChoice
from .services.invites import (
    InviteAcceptance,
    InviteClosedError,
    InviteRevocation,
)
from .services.login_links import (
    LinkExpiredError,
    LoginLinkCheck,
    LoginLinkIssue,
    LoginLinkSpend,
)
from .services.members import (
    MemberChangeRefusedError,
    MemberDeactivation,
    MemberDemotion,
    MemberPromotion,
    MemberReactivation,
)
from .services.model_services import InviteModelService, MemberModelService

# a login link or a signup logs the member in as a password login would
PASSWORD_BACKEND = "django.contrib.auth.backends.ModelBackend"

# set by a login link: for a short while the member may set a password without the
# old one, so a browser left logged in does not keep that power for months
SETS_PASSWORD = "sets_password"


class Login(auth_views.LoginView):
    template_name = "users/login.html"
    redirect_authenticated_user = True


class Logout(auth_views.LogoutView):
    pass


class PasswordReset(auth_views.PasswordResetView):
    template_name = "registration/password_reset_form.html"
    email_template_name = "registration/password_reset_email.txt"
    subject_template_name = "registration/password_reset_subject.txt"
    success_url = reverse_lazy("users:password_reset_done")

    @property
    def extra_email_context(self) -> dict:
        # the request's Host header must not choose where a reset link points
        return {"site_url": site_url()}


class PasswordResetDone(auth_views.PasswordResetDoneView):
    template_name = "registration/password_reset_done.html"


class PasswordResetConfirm(auth_views.PasswordResetConfirmView):
    template_name = "registration/password_reset_confirm.html"
    post_reset_login = True
    success_url = reverse_lazy("photos:gallery")


class PasswordSet(auth_views.PasswordChangeView):
    template_name = "users/password_set.html"
    success_url = reverse_lazy("users:profile")

    def get_form_class(self) -> type[forms.Form]:
        since = self.request.session.get(SETS_PASSWORD, 0)
        fresh = time.time() - since < settings.SET_PASSWORD_SECONDS
        if fresh or not self.request.user.has_usable_password():
            return SetPasswordForm
        return super().get_form_class()

    def form_valid(self, form: forms.Form) -> HttpResponse:
        response = super().form_valid(form)
        self.request.session.pop(SETS_PASSWORD, None)
        messages.success(self.request, _("The password is saved."))
        return response


class Profile(GenericView):
    template_name = "users/profile.html"
    form_class = ProfileForm

    def get(self, request: HttpRequest) -> HttpResponse:
        return self._render(self.get_form(instance=request.user))

    def post(self, request: HttpRequest) -> HttpResponse:
        form = self.get_form(data=request.POST, instance=request.user)
        if not form.is_valid():
            return self._render(form)

        # only the address: a digest run may have just moved digest_sent_at
        form.save(commit=False).save(update_fields=["email"])
        messages.success(request, _("Saved."))
        return redirect("users:profile")

    def _render(self, form: ProfileForm) -> HttpResponse:
        digest = DigestForm(instance=self.request.user)
        return self.render_to_response(self.get_context_data(form=form, digest=digest))


class DigestOptIn(GenericView):
    # no password: the news goes only to the address the profile already holds
    def post(self, request: HttpRequest) -> HttpResponse:
        if not request.user.email:
            # nowhere to send it; the page offers no checkbox without an address
            return redirect("users:profile")
        form = DigestForm(data=request.POST)
        form.is_valid()  # a checkbox is always valid
        DigestChoice.run(
            request.user, form.cleaned_data["wants_digest"], timezone.now()
        )
        messages.success(request, _("Saved."))
        return redirect("users:profile")


class LoginLinkUse(GenericView):
    template_name = "users/login_link.html"

    def get(self, request: HttpRequest, token: str) -> HttpResponse:
        try:
            member = LoginLinkCheck.run(token, timezone.now())
        except LinkExpiredError:
            return self._expired()

        return self.render_to_response(self.get_context_data(member=member))

    def post(self, request: HttpRequest, token: str) -> HttpResponse:
        try:
            member = LoginLinkSpend.run(token, timezone.now())
        except LinkExpiredError:
            return self._expired()

        login(request, member, backend=PASSWORD_BACKEND)
        request.session[SETS_PASSWORD] = time.time()
        return redirect("users:password_set")

    def _expired(self) -> HttpResponse:
        return TemplateResponse(
            self.request, "users/login_link_expired.html", status=410
        )


class Invites(StaffOnlyMixin, GenericView):
    template_name = "users/invites.html"
    form_class = InviteForm

    def get(self, request: HttpRequest) -> HttpResponse:
        return self._render(self.get_form())

    def post(self, request: HttpRequest) -> HttpResponse:
        form = self.get_form(data=request.POST)
        if not form.is_valid():
            return self._render(form)

        form.instance.created_by = request.user
        form.save()
        return redirect("users:invites")

    def _render(self, form: InviteForm) -> HttpResponse:
        rows = InviteModelService.rows(timezone.now())
        return self.render_to_response(
            self.get_context_data(
                form=form, rows=rows, valid_days=settings.INVITE_VALID_DAYS
            )
        )


class InviteSignup(GenericModelView):
    template_name = "users/invite_signup.html"
    form_class = SignupForm
    queryset = Invite.objects.all()
    lookup_field = "token"

    def get(self, request: HttpRequest, token: str) -> HttpResponse:
        invite = self.object = self.get_object()
        if not invite.is_open(timezone.now()):
            return self._closed()

        return self.render_to_response(self.get_context_data(form=self.get_form()))

    def post(self, request: HttpRequest, token: str) -> HttpResponse:
        now = timezone.now()
        invite = self.object = self.get_object()
        if not invite.is_open(now):
            return self._closed()

        form = self.get_form(data=request.POST)
        if not form.is_valid():
            return self.render_to_response(self.get_context_data(form=form))

        try:
            user = InviteAcceptance.run(invite, form.save(commit=False), now)
        except InviteClosedError as e:
            self.object = e.invite
            return self._closed()

        login(request, user, backend=PASSWORD_BACKEND)
        return redirect("photos:gallery")

    def _closed(self) -> HttpResponse:
        invite = self.object
        return TemplateResponse(
            self.request,
            "users/invite_closed.html",
            {"revoked": invite.is_revoked},
            status=410,
        )


class InviteRevoke(StaffOnlyMixin, GenericModelView):
    queryset = Invite.objects.all()

    def post(self, request: HttpRequest, pk: int) -> HttpResponse:
        InviteRevocation.run(self.get_object(), timezone.now())
        return redirect("users:invites")


class Members(StaffOnlyMixin, GenericView):
    template_name = "users/members.html"

    def get(self, request: HttpRequest) -> HttpResponse:
        members = MemberModelService.listed()
        return self.render_to_response(self.get_context_data(members=members))


class MemberAction(StaffOnlyMixin, GenericModelView):
    """One change to an active member; a refused one is named on the page."""

    def get_queryset(self) -> QuerySet:
        return MemberModelService.active()

    def change(self, member: User) -> None:
        raise NotImplementedError

    def post(self, request: HttpRequest, pk: int) -> HttpResponse:
        try:
            self.change(self.get_object())
        except MemberChangeRefusedError as e:
            messages.error(request, str(e))
        return redirect("users:members")


class MemberPromote(MemberAction):
    def change(self, member: User) -> None:
        MemberPromotion.run(member)


class MemberDemote(MemberAction):
    def change(self, member: User) -> None:
        MemberDemotion.run(self.request.user, member)


class MemberDeactivate(MemberAction):
    def change(self, member: User) -> None:
        MemberDeactivation.run(self.request.user, member, timezone.now())


class MemberReactivate(MemberAction):
    def get_queryset(self) -> QuerySet:
        return MemberModelService.deactivated()

    def change(self, member: User) -> None:
        MemberReactivation.run(member)


class MemberLoginLink(StaffOnlyMixin, GenericModelView):
    template_name = "users/login_link_made.html"

    def get_queryset(self) -> QuerySet:
        return MemberModelService.login_link_takers()

    def post(self, request: HttpRequest, pk: int) -> HttpResponse:
        member = self.object = self.get_object()
        path = reverse("users:login_link", args=[LoginLinkIssue.run(member)])
        link = site_url(path)
        return self.render_to_response(
            self.get_context_data(
                member=member, link=link, valid_days=settings.LOGIN_LINK_VALID_DAYS
            )
        )
