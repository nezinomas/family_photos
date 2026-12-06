from collections.abc import Callable

from django.http import HttpRequest, HttpResponse


class PrivateResponses:
    """Every answer is one visitor's own, so one whose view set no Cache-Control is
    marked private.

    A CDN keeps an address by its file extension: without this Cloudflare holds the
    login redirect of a `/media/….jpg` address for 20 minutes and its 404 for three,
    and hands them to members in place of the image.
    """

    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        response = self.get_response(request)
        if not response.has_header("Cache-Control"):
            response["Cache-Control"] = "private"
        return response
