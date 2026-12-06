from django.urls import path

from . import views

app_name = "photos"

urlpatterns = [
    path("", views.Gallery.as_view(), name="gallery"),
    path("nuotrauka/<int:number>/", views.PhotoPage.as_view(), name="photo"),
    path(
        "nuotrauka/<int:number>/keisti/", views.PhotoEdit.as_view(), name="photo_edit"
    ),
    path(
        "nuotrauka/<int:number>/komentaras/",
        views.CommentCreate.as_view(),
        name="comment",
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
