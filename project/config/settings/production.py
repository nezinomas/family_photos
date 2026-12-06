import copy

from django.utils.csp import CSP

from .base import *

DEBUG = False


ALLOWED_HOSTS = ENV["ALLOWED_HOSTS"]


SITE_URL = SITE["url"]


MAILERS = {
    "default": {
        "BACKEND": "django.core.mail.backends.smtp.EmailBackend",
        "OPTIONS": {
            "host": EMAIL["host"],
            "port": EMAIL["port"],
            "username": EMAIL["user"],
            "password": EMAIL["password"],
            # 465 speaks TLS from the first byte; any other port starts plain, upgrades
            "use_ssl": EMAIL["port"] == 465,
            "use_tls": EMAIL["port"] != 465,
            "timeout": 30,
        },
    },
}
DEFAULT_FROM_EMAIL = SERVER_EMAIL = EMAIL["from"]


# nginx serves a file only after photos:media allowed it, through this
# internal location (see README, Deploy).
MEDIA_ACCEL_PREFIX = "/protected-media/"


TEMPLATES = copy.deepcopy(TEMPLATES)
TEMPLATES[0]["APP_DIRS"] = False  # Django refuses APP_DIRS together with loaders
TEMPLATES[0]["OPTIONS"]["loaders"] = [
    (
        "django.template.loaders.cached.Loader",
        [
            "django.template.loaders.filesystem.Loader",
            "django.template.loaders.app_directories.Loader",
        ],
    ),
]


STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {
        "BACKEND": "django.contrib.staticfiles.storage.ManifestStaticFilesStorage"
    },
}


SECURE_CSP = {
    "default-src": [CSP.SELF],
    "script-src": [CSP.SELF, CSP.NONCE],
    "style-src": [CSP.SELF],
    "img-src": [CSP.SELF, "data:"],
    "font-src": [CSP.SELF],
    "base-uri": [CSP.SELF],
    "form-action": [CSP.SELF],
    "frame-ancestors": [CSP.NONE],
}


SECURE_HSTS_SECONDS = 31536000  # 1 year
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_SSL_REDIRECT = True
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_REFERRER_POLICY = "same-origin"

SESSION_COOKIE_SECURE = True
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"

CSRF_COOKIE_SECURE = True
CSRF_COOKIE_HTTPONLY = True

X_FRAME_OPTIONS = "DENY"


LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "timestamped": {"format": "%(asctime)s %(levelname)s %(name)s: %(message)s"}
    },
    "handlers": {
        "logfile": {
            "class": "logging.handlers.WatchedFileHandler",
            "filename": ENV["LOG_FILE"],
            "formatter": "timestamped",
        },
    },
    "loggers": {
        "django": {
            "handlers": ["logfile"],
            "level": "ERROR",
            "propagate": False,
        },
        "project": {
            "handlers": ["logfile"],
            "level": "INFO",
            "propagate": False,
        },
    },
}
