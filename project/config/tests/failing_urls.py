from django.urls import path

from ..urls import urlpatterns as site_urlpatterns


def broken(request):
    raise RuntimeError("a bug in a view")


# the site's own pages too, so the error page can link to them
urlpatterns = [path("sugedo/", broken), *site_urlpatterns]
