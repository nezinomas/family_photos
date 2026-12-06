import os

from ..options import as_settings, read_options
from .base import *

# the suite tests the defaults, whatever the developer's .conf [options] says
globals().update(as_settings(read_options({})))

DEBUG = False

MAILERS = {"default": {"BACKEND": "django.core.mail.backends.locmem.EmailBackend"}}
SITE_URL = "http://testserver"

TEMPLATES[0]["OPTIONS"]["debug"] = False

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": ":memory:",
        "TIMEOUT": 25,
    }
}

# DB_HOST runs the tests on MariaDB (GitHub Actions, or the PC's own server): sqlite
# cannot show Lithuanian collation, case or constraint behaviour (plan photos-v1 P5).
if os.environ.get("DB_HOST"):
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.mysql",
            "NAME": os.environ.get("DB_NAME", "family_photos"),
            "USER": os.environ.get("DB_USER", "root"),
            "PASSWORD": os.environ.get("DB_PASSWORD", ""),
            "HOST": os.environ["DB_HOST"],
            "PORT": os.environ.get("DB_PORT", "3306"),
            "OPTIONS": {"charset": "utf8mb4"},
            "TEST": {
                "CHARSET": "utf8mb4",
                "COLLATION": "utf8mb4_uca1400_lithuanian_as_ci",
            },
        }
    }

PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
