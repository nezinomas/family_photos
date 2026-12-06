from django.conf import settings


def site_url(path: str = "") -> str:
    """The site's own address, with a path of it: where no request exists, and
    where the request's Host header must not choose where a link points."""
    return settings.SITE_URL.rstrip("/") + path
