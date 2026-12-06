"""How the site logs on the server: Django's errors and the project's own lines go
to the log file. settings/production.py reads it."""


def logging_config(log_file: str) -> dict:
    return {
        "version": 1,
        "disable_existing_loggers": False,
        "formatters": {
            "timestamped": {"format": "%(asctime)s %(levelname)s %(name)s: %(message)s"}
        },
        "handlers": {
            "logfile": {
                "class": "logging.handlers.WatchedFileHandler",
                "filename": log_file,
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
