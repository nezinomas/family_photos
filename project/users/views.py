import time

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth import views as auth_views
from django.contrib.auth.forms import SetPasswordForm
from django.contrib.auth.mixins import UserPassesTestMixin
from django.db import transaction
from django.shortcuts import redirect
from django.template.response import TemplateResponse
from django.urls import reverse, reverse_lazy
from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from vanilla import GenericModelView, GenericView

from .forms import DigestForm, InviteForm, ProfileForm, SignupForm
from .models import Invite, LoginLink, User, token_hash
from .services.members import MemberChange, MemberChangeRefusedError

# set by a login link: for a short while the member may set a password without the
# old one, so a browser left logged in does not keep that power for months
SETS_PASSWORD = "sets_password"
SETS_PASSWORD_SECONDS = 30 * 60


class StaffOnlyMixin(UserPassesTestMixin):
    def test_func(self):
        return self.request.user.is_staff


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
    def extra_email_context(self):
        # the request's Host header must not choose where a reset link points
        return {"site_url": settings.SITE_URL.rstrip("/")}


class PasswordResetDone(auth_views.PasswordResetDoneView):
    template_name = "registration/password_reset_done.html"


class PasswordResetConfirm(auth_views.PasswordResetConfirmView):
    template_name = "registration/password_reset_confirm.html"
    post_reset_login = True
    success_url = reverse_lazy("photos:gallery")


class PasswordSet(auth_views.PasswordChangeView):
    template_name = "users/password_set.html"
    success_url = reverse_lazy("users:profile")

    def get_form_class(self):
        since = self.request.session.get(SETS_PASSWORD, 0)
        fresh = time.time() - since < SETS_PASSWORD_SECONDS
        if fresh or not self.request.user.has_usable_password():
            return SetPasswordForm
        return super().get_form_class()

    def form_valid(self, form):
        response = super().form_valid(form)
        self.request.session.pop(SETS_PASSWORD, None)
        messages.success(self.request, _("The password is saved."))
        return response


class Profile(GenericView):
    template_name = "users/profile.html"
    form_class = ProfileForm

    def get(self, request):
        return self._render(self.get_form(instance=request.user))

    def post(self, request):
        form = self.get_form(data=request.POST, instance=request.user)
        if not form.is_valid():
            return self._render(form)

        # only the address: a digest run may have just moved digest_sent_at
        form.save(commit=False).save(update_fields=["email"])
        messages.success(request, _("Saved."))
        return redirect("users:profile")

    def _render(self, form):
        digest = DigestForm(instance=self.request.user)
        return self.render_to_response(self.get_context_data(form=form, digest=digest))


class DigestOptIn(GenericView):
    # no password: the news goes only to the address the profile already holds
    def post(self, request):
        user = request.user
        was_in = user.wants_digest
        form = DigestForm(data=request.POST, instance=user)
        form.is_valid()  # a checkbox is always valid; this sets user.wants_digest
        fields = ["wants_digest"]
        if not user.email:
            # nowhere to send it; the page offers no checkbox without an address
            return redirect("users:profile")
        if user.wants_digest and not was_in:
            # the first letter carries what is new from here, not since signing up
            user.digest_sent_at = timezone.now()
            fields.append("digest_sent_at")
        # only what changed: a digest run may have just moved digest_sent_at
        user.save(update_fields=fields)
        messages.success(request, _("Saved."))
        return redirect("users:profile")


class LoginLinkUse(GenericView):
    template_name = "users/login_link.html"

    def get(self, request, token):
        link = self._link(token)
        if link is None or not link.works(timezone.now()):
            return self._expired()

        return self.render_to_response(self.get_context_data(member=link.user))

    def post(self, request, token):
        with transaction.atomic():
            link = self._link(token, lock=True)
            if link is None or not link.works(timezone.now()):
                return self._expired()
            link.used_at = timezone.now()
            link.save(update_fields=["used_at"])

        login(request, link.user, backend="django.contrib.auth.backends.ModelBackend")
        request.session[SETS_PASSWORD] = time.time()
        return redirect("users:password_set")

    def _link(self, token, lock=False):
        links = LoginLink.objects.select_related("user")
        if lock:
            links = links.select_for_update()
        return links.filter(token_hash=token_hash(token)).first()

    def _expired(self):
        return TemplateResponse(
            self.request, "users/login_link_expired.html", status=410
        )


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
    # a deactivated account takes only reactivation; an active one every other action
    action = ""

    def get_queryset(self):
        return User.objects.filter(is_active=self.action != "reactivate")

    def post(self, request, pk):
        try:
            MemberChange.apply(request.user, self.get_object(), self.action)
        except MemberChangeRefusedError as e:
            messages.error(request, str(e))
        return redirect("users:members")


class MemberLoginLink(StaffOnlyMixin, GenericModelView):
    template_name = "users/login_link_made.html"
    # never for an administrator: one could log in as another and set their password
    queryset = User.objects.filter(is_active=True, is_staff=False)

    def post(self, request, pk):
        member = self.object = self.get_object()
        path = reverse("users:login_link", args=[LoginLink.issue(member)])
        link = request.build_absolute_uri(path)
        return self.render_to_response(self.get_context_data(member=member, link=link))
