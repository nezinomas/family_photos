from django.conf import settings
from django.urls import include, path

urlpatterns = [
    path("", include("project.users.urls")),
    path("", include("project.photos.urls")),
]

if "debug_toolbar" in settings.INSTALLED_APPS:
    urlpatterns += [path("__debug__/", include("debug_toolbar.urls"))]
