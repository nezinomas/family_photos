from django import forms
from django.contrib.auth.forms import UserCreationForm

from .models import Invite, User


class InviteForm(forms.ModelForm):
    class Meta:
        model = Invite
        fields = ["name"]


class SignupForm(UserCreationForm):
    class Meta(UserCreationForm.Meta):
        model = User
        fields = ["username", "first_name", "last_name"]
        labels = {"first_name": "Vardas", "last_name": "Pavardė"}
