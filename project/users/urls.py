from django.contrib.auth.decorators import login_not_required
from django.urls import path

from . import views

app_name = "users"

urlpatterns = [
    path("prisijungti/", login_not_required(views.Login.as_view()), name="login"),
    path("atsijungti/", views.Logout.as_view(), name="logout"),
    path("pakvietimai/", views.Invites.as_view(), name="invites"),
    path(
        "pakvietimai/<int:pk>/atsaukti/",
        views.InviteRevoke.as_view(),
        name="invite_revoke",
    ),
    path(
        "pakvietimas/<str:token>/",
        login_not_required(views.InviteSignup.as_view()),
        name="invite_signup",
    ),
]
