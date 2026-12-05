from .base import *

DEBUG = False

TEMPLATES[0]["OPTIONS"]["debug"] = False

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": ":memory:",
        "TIMEOUT": 25,
    }
}

PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
