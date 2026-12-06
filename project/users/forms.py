from django import forms
from django.contrib.auth.forms import UserCreationForm
from django.utils.translation import gettext_lazy as _

from .models import Invite, User


class InviteForm(forms.ModelForm):
    class Meta:
        model = Invite
        fields = ["name"]


class UniqueEmailMixin:
    # the column's own unique check is case-sensitive on sqlite
    def clean_email(self) -> str:
        email = self.cleaned_data["email"]
        taken = User.objects.filter(email__iexact=email).exclude(pk=self.instance.pk)
        if email and taken.exists():
            raise forms.ValidationError(_("A member with this email already exists."))
        return email or None


class SignupForm(UniqueEmailMixin, UserCreationForm):
    class Meta(UserCreationForm.Meta):
        model = User
        fields = ["username", "first_name", "last_name", "email"]
        labels = {"first_name": _("First name"), "last_name": _("Last name")}


class DigestForm(forms.ModelForm):
    class Meta:
        model = User
        fields = ["wants_digest"]


class ProfileForm(UniqueEmailMixin, forms.ModelForm):
    # a browser left logged in must not be able to point password resets elsewhere
    password = forms.CharField(
        label=_("Current password"),
        strip=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "current-password"}),
    )

    class Meta:
        model = User
        fields = ["email"]

    def clean_password(self) -> str:
        password = self.cleaned_data["password"]
        if not self.instance.check_password(password):
            raise forms.ValidationError(_("The password is wrong."))
        return password
