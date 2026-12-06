from django.urls import path

from . import views

app_name = "photos"

urlpatterns = [
    path("", views.Gallery.as_view(), name="gallery"),
    path("perziura-ekrane/", views.ViewerList.as_view(), name="viewer"),
    path("ikelti/", views.Upload.as_view(), name="upload"),
    path("nuotrauka/<int:number>/", views.PhotoPage.as_view(), name="photo"),
    path(
        "nuotrauka/<int:number>/keisti/", views.PhotoEdit.as_view(), name="photo_edit"
    ),
    path("nuotrauka/<int:number>/istorija/", views.History.as_view(), name="history"),
    path(
        "nuotrauka/<int:number>/istorija/<int:pk>/atkurti/",
        views.Restore.as_view(),
        name="restore",
    ),
    path(
        "nuotrauka/<int:number>/sujungti/",
        views.PhotoMergeView.as_view(),
        name="photo_merge",
    ),
    path(
        "nuotrauka/<int:number>/komentaras/",
        views.CommentCreate.as_view(),
        name="comment",
    ),
    path(
        "komentaras/<int:pk>/keisti/",
        views.CommentUpdate.as_view(),
        name="comment_edit",
    ),
    path(
        "komentaras/<int:pk>/trinti/",
        views.CommentDelete.as_view(),
        name="comment_delete",
    ),
    path("zyma/<int:pk>/salinti/", views.TagRemove.as_view(), name="tag_remove"),
    path("asmuo/<int:pk>/", views.PersonPage.as_view(), name="person"),
    path("asmuo/<int:pk>/tai-as/", views.PersonClaimView.as_view(), name="person_me"),
    path(
        "asmuo/<int:pk>/sujungti/",
        views.PersonMergeView.as_view(),
        name="person_merge",
    ),
    path("media/<path:path>", views.Media.as_view(), name="media"),
    path("perziura/", views.Review.as_view(), name="review"),
    path("perziura/<int:number>/", views.BatchReview.as_view(), name="batch"),
    path(
        "perziura/<int:number>/skelbti/",
        views.BatchPublish.as_view(),
        name="batch_publish",
    ),
    path(
        "perziura/nuotrauka/<int:number>/rodyti/",
        views.PhotoToggle.as_view(),
        name="photo_toggle",
    ),
]
