from django.contrib.auth.decorators import login_not_required
from django.urls import path

from . import views

app_name = "users"

urlpatterns = [
    path("prisijungti/", login_not_required(views.Login.as_view()), name="login"),
    path("atsijungti/", views.Logout.as_view(), name="logout"),
    path(
        "slaptazodis/pamirsau/",
        login_not_required(views.PasswordReset.as_view()),
        name="password_reset",
    ),
    path(
        "slaptazodis/issiusta/",
        login_not_required(views.PasswordResetDone.as_view()),
        name="password_reset_done",
    ),
    path(
        "slaptazodis/naujas/<uidb64>/<token>/",
        login_not_required(views.PasswordResetConfirm.as_view()),
        name="password_reset_confirm",
    ),
    path("slaptazodis/", views.PasswordSet.as_view(), name="password_set"),
    path("profilis/", views.Profile.as_view(), name="profile"),
    path("profilis/naujienos/", views.DigestOptIn.as_view(), name="digest"),
    path(
        "prisijungimas/<str:token>/",
        login_not_required(views.LoginLinkUse.as_view()),
        name="login_link",
    ),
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
        "nariai/<int:pk>/ijungti/",
        views.MemberAction.as_view(action="reactivate"),
        name="member_reactivate",
    ),
    path(
        "nariai/<int:pk>/nuoroda/",
        views.MemberLoginLink.as_view(),
        name="member_login_link",
    ),
    path(
        "pakvietimas/<str:token>/",
        login_not_required(views.InviteSignup.as_view()),
        name="invite_signup",
    ),
]
