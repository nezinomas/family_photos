"""How the site logs on the server: Django's errors and the project's own lines go
to the log file, and Django's errors (a server error first of all) also by mail to
ADMINS, as relatives do not report a broken page. settings/production.py reads it."""

import logging
import smtplib

from django.core.exceptions import ImproperlyConfigured
from django.http import HttpRequest
from django.utils.datastructures import MultiValueDict
from django.utils.log import AdminEmailHandler
from django.views.debug import SafeExceptionReporterFilter

LOG_FILE = "logfile"


def logging_config(log_file: str) -> dict:
    return {
        "version": 1,
        "disable_existing_loggers": False,
        "filters": {
            "require_debug_false": {"()": "django.utils.log.RequireDebugFalse"},
        },
        "formatters": {
            "timestamped": {"format": "%(asctime)s %(levelname)s %(name)s: %(message)s"}
        },
        "handlers": {
            LOG_FILE: {
                "class": "logging.handlers.WatchedFileHandler",
                "filename": log_file,
                "formatter": "timestamped",
            },
            # sent by the default mailer, the site's own SMTP
            "mail_admins": {
                "level": "ERROR",
                "filters": ["require_debug_false"],
                "class": "project.config.logs.ErrorMail",
            },
        },
        "loggers": {
            "django": {
                "handlers": [LOG_FILE, "mail_admins"],
                "level": "ERROR",
                "propagate": False,
            },
            # requests Django refuses (another site's name, too many fields): a
            # stranger can send them without end, so the log keeps them, no mail
            "django.security": {
                "handlers": [LOG_FILE],
                "level": "ERROR",
                "propagate": False,
            },
            "project": {
                "handlers": [LOG_FILE],
                "level": "INFO",
                "propagate": False,
            },
        },
    }


class ErrorMail(AdminEmailHandler):
    """Django's error mail, but a mail server that refuses it or does not answer
    leaves one line in the log: since Django 6.1 the failure would rise into the
    request as a new error, mailed again by each middleware, and the visitor would
    lose the error page."""

    def send_mail(self, subject: str, message: str, *args, **kwargs) -> None:
        try:
            super().send_mail(subject, message, *args, **kwargs)
        except (smtplib.SMTPException, OSError) as error:
            # a line logged while a handler sends is dropped (Python 3.13 guards
            # against a loop), so the note goes to the log file's handler itself
            note = logging.makeLogRecord(
                {
                    "name": __name__,
                    "levelno": logging.ERROR,
                    "levelname": "ERROR",
                    "msg": "error mail not sent: %r",
                    "args": (error,),
                }
            )
            logging.getHandlerByName(LOG_FILE).handle(note)


class ErrorReport(SafeExceptionReporterFilter):
    """What an error report (the mail to ADMINS) shows of a form: names, never
    values, as a password is no business of a mail; set as
    DEFAULT_EXCEPTION_REPORTER_FILTER. Django already hides the session cookie."""

    def get_post_parameters(self, request: HttpRequest | None) -> MultiValueDict:
        if request is None:
            return MultiValueDict()
        return self.get_cleansed_multivaluedict(request, request.POST)

    def get_cleansed_multivaluedict(
        self, request: HttpRequest, multivaluedict: MultiValueDict
    ) -> MultiValueDict:
        if not self.is_active(request):
            return multivaluedict
        cleansed = multivaluedict.copy()
        for key in cleansed:
            cleansed[key] = self.cleansed_substitute
        return cleansed


def administrators(email: dict) -> list[str]:
    """Who gets the error mail: `.conf`'s [email] admins, at least one address. The
    server does not start without one, so its errors cannot go to nobody."""
    admins = email.get("admins", [])
    if (
        type(admins) is not list
        or not admins
        or not all(type(address) is str and "@" in address for address in admins)
    ):
        raise ImproperlyConfigured(
            ".conf [email] admins must list the addresses that get error mail, "
            'e.g. admins = ["you@example.com"]'
        )
    return admins
