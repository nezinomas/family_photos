import tomllib as toml
from pathlib import Path

from django.utils.translation import gettext_lazy as _

PROJECT_APPS = [
    "users",
    "photos",
]


AUTH_USER_MODEL = "users.User"


BASE_DIR = Path(__file__).absolute()
PROJECT_ROOT = BASE_DIR.parent.parent.parent.parent
SITE_ROOT = BASE_DIR.parent.parent.parent


# Take environment variables from .conf file
with open(PROJECT_ROOT / ".conf", "rb") as f:
    toml = toml.load(f)

    ENV = toml["django"]
    DB = toml["database"]
    EMAIL = toml.get("email", {})
    SITE = toml.get("site", {})


LOGOUT_REDIRECT_URL = "users:login"
LOGIN_REDIRECT_URL = "photos:gallery"
LOGIN_URL = "users:login"


# Where no request exists (createadmin, send_digest) links start here.
SITE_URL = SITE.get("url", "http://localhost:8000")


# Development prints mail to the console; production sends it over SMTP from [email].
MAILERS = {"default": {"BACKEND": "django.core.mail.backends.console.EmailBackend"}}
DEFAULT_FROM_EMAIL = EMAIL.get("from", "webmaster@localhost")


# Media is never served by the web server directly: every file goes through
# photos:media, which checks the login (see MEDIA_ACCEL_PREFIX in production).
MEDIA_ROOT = ENV["MEDIA_ROOT"]
MEDIA_URL = "/media/"
MEDIA_ACCEL_PREFIX = ""


STATIC_URL = "/static/"
STATICFILES_DIRS = [SITE_ROOT / "static"]
STATIC_ROOT = PROJECT_ROOT / "staticfiles"


DEBUG = False


SECRET_KEY = ENV["SECRET_KEY"]


ALLOWED_HOSTS = []


DATABASES = {"default": DB}
DEFAULT_AUTO_FIELD = "django.db.models.AutoField"


# Lithuanian is the site's language: texts are English msgids translated in
# project/locale/lt/LC_MESSAGES/django.po.
LANGUAGE_CODE = "lt"
LANGUAGES = [
    ("lt", _("Lithuanian")),
    ("en", _("English")),
]
LOCALE_PATHS = [SITE_ROOT / "locale"]
TIME_ZONE = "Europe/Vilnius"
USE_I18N = True
USE_TZ = True


TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [SITE_ROOT / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "django.template.context_processors.static",
                "django.template.context_processors.csp",
            ],
        },
    },
]


MIDDLEWARE = [
    # first, so it marks the answers the others make too (redirects, 404)
    "project.config.middleware.PrivateResponses",
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "project.users.middleware.LoginRequired",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "django.middleware.csp.ContentSecurityPolicyMiddleware",
]


SESSION_SERIALIZER = "django.contrib.sessions.serializers.JSONSerializer"
SESSION_COOKIE_AGE = 90 * 24 * 60 * 60


INSTALLED_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
]
INSTALLED_APPS.extend(f"project.{app}" for app in PROJECT_APPS)


ROOT_URLCONF = "project.config.urls"


WSGI_APPLICATION = "project.config.wsgi.application"


AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator",  # noqa: E501
    },
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.CommonPasswordValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.NumericPasswordValidator",
    },
]


# An invite link works this many days after it is made.
INVITE_VALID_DAYS = 7

# A login link made on the Members page works once, this many days after it is made.
LOGIN_LINK_VALID_DAYS = 7

# The largest archive zip the review page takes (bigger ones: import_archive).
ARCHIVE_UPLOAD_MAX_BYTES = 2 * 1024 * 1024 * 1024
