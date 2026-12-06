from .base import *

DEBUG = True


ALLOWED_HOSTS = ENV["ALLOWED_HOSTS"]


INSTALLED_APPS += [
    "debug_toolbar",
    "django_extensions",
]


STATIC_ROOT = None


MIDDLEWARE = [
    "debug_toolbar.middleware.DebugToolbarMiddleware",
] + MIDDLEWARE


# the debug toolbar compares the request's address, never a host name
INTERNAL_IPS = ["127.0.0.1"]


CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.dummy.DummyCache",
    }
}
