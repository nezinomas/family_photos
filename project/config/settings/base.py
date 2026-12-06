import os
import tomllib
from pathlib import Path

from django.utils.translation import gettext_lazy as _

from ..options import DAY, HOUR, MB, MINUTE, options_table, read_options

PROJECT_APPS = [
    "users",
    "photos",
]


AUTH_USER_MODEL = "users.User"


# the repository, and the project/ folder in it
PROJECT_ROOT = Path(__file__).absolute().parents[3]
SITE_ROOT = PROJECT_ROOT / "project"


# the machine's own settings and secrets, outside git
with open(PROJECT_ROOT / ".conf", "rb") as f:
    conf = tomllib.load(f)

    ENV = conf["django"]
    DB = conf["database"]
    EMAIL = conf.get("email", {})
    SITE = conf.get("site", {})
    # what an administrator may change, each with a default (config/options.py);
    # the suite tests the defaults, whatever the developer's .conf says
    OPTIONS = read_options(options_table(conf, os.environ))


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
                "project.photos.query.keys",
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
SESSION_COOKIE_AGE = OPTIONS["session_days"] * DAY


# What an administrator may change (config/options.py), in the units the code
# reads; a size as MB for messages and as bytes for checks.
INVITE_VALID_DAYS = OPTIONS["invite_valid_days"]
LOGIN_LINK_VALID_DAYS = OPTIONS["login_link_valid_days"]
SET_PASSWORD_SECONDS = OPTIONS["set_password_minutes"] * MINUTE
ARCHIVE_UPLOAD_MAX_BYTES = OPTIONS["archive_max_mb"] * MB
PHOTO_MAX_MB = OPTIONS["photo_max_mb"]
PHOTO_MAX_BYTES = PHOTO_MAX_MB * MB
PHOTO_MAX_PIXELS = OPTIONS["photo_max_megapixels"] * 1_000_000
UPLOAD_MAX_FILES = OPTIONS["upload_max_files"]
UPLOAD_MAX_TOTAL_MB = OPTIONS["upload_max_total_mb"]
UPLOAD_MAX_TOTAL_BYTES = UPLOAD_MAX_TOTAL_MB * MB
WEB_SIZE = OPTIONS["web_size_px"]
THUMB_SIZE = OPTIONS["thumb_size_px"]
WEB_QUALITY = OPTIONS["web_quality"]
THUMB_QUALITY = OPTIONS["thumb_quality"]
HEIC_QUALITY = OPTIONS["heic_quality"]
DUPLICATE_THRESHOLD = OPTIONS["duplicate_threshold"]
DIGEST_SETTLE_MINUTES = OPTIONS["digest_settle_minutes"]
GALLERY_PAGE_SIZE = OPTIONS["gallery_page_size"]
GALLERY_EAGER_TILES = OPTIONS["gallery_eager_tiles"]
GALLERY_TOP_PEOPLE = OPTIONS["gallery_top_people"]
GALLERY_MAX_PAGES = OPTIONS["gallery_max_pages"]
MEDIA_MAX_AGE = OPTIONS["media_cache_hours"] * HOUR


# an error report (the mail to ADMINS) shows a form's field names, never values
DEFAULT_EXCEPTION_REPORTER_FILTER = "project.config.logs.ErrorReport"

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
