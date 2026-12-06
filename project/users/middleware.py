from collections.abc import Callable
from urllib.parse import urlsplit

from django.contrib.auth.middleware import LoginRequiredMiddleware
from django.contrib.auth.views import redirect_to_login
from django.http import HttpRequest, HttpResponse
from django.shortcuts import resolve_url


class LoginRequired(LoginRequiredMiddleware):
    """Django's, except that an htmx request whose session ended is sent to log in
    as a whole page, returning to the page it came from, instead of a login form
    swapped into the gallery."""

    def handle_no_permission(
        self, request: HttpRequest, view_func: Callable
    ) -> HttpResponse:
        if "HX-Request" not in request.headers:
            return super().handle_no_permission(request, view_func)

        current = urlsplit(request.headers.get("HX-Current-URL", ""))
        back = request.path
        if current.netloc == request.get_host() and current.path.startswith("/"):
            back = current.path + (f"?{current.query}" if current.query else "")
        login = redirect_to_login(
            back,
            resolve_url(self.get_login_url(view_func)),
            self.get_redirect_field_name(view_func),
        )
        response = HttpResponse()
        response["HX-Redirect"] = login["Location"]
        return response
