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
    path("nariai/", views.Members.as_view(), name="members"),
    path(
        "nariai/<int:pk>/administratorius/",
        views.MemberAction.as_view(action="promote"),
        name="member_promote",
    ),
    path(
        "nariai/<int:pk>/narys/",
        views.MemberAction.as_view(action="demote"),
        name="member_demote",
    ),
    path(
        "nariai/<int:pk>/isjungti/",
        views.MemberAction.as_view(action="deactivate"),
        name="member_deactivate",
    ),
    path(
        "pakvietimas/<str:token>/",
        login_not_required(views.InviteSignup.as_view()),
        name="invite_signup",
    ),
]
