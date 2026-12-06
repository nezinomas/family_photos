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
    def clean_email(self):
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


class ProfileForm(UniqueEmailMixin, forms.ModelForm):
    class Meta:
        model = User
        fields = ["email"]
