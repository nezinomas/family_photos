from django.utils.csp import CSP

from ..logs import administrators, logging_config
from ..mail import mail_server
from .base import *

DEBUG = False


ALLOWED_HOSTS = ENV["ALLOWED_HOSTS"]


SITE_URL = SITE["url"]


MAILERS = {
    "default": {
        "BACKEND": "django.core.mail.backends.smtp.EmailBackend",
        "OPTIONS": mail_server(EMAIL),
    },
}
DEFAULT_FROM_EMAIL = SERVER_EMAIL = EMAIL["from"]
# who gets a server error's mail (LOGGING below)
ADMINS = administrators(EMAIL)


# nginx serves a file only after photos:media allowed it, through this
# internal location (see README, Deploy).
MEDIA_ACCEL_PREFIX = "/protected-media/"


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


LOGGING = logging_config(ENV["LOG_FILE"])
