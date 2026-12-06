from django.contrib.auth.signals import user_logged_in
from django.dispatch import receiver

from .models import User
from .services.login_links import drop_login_links


@receiver(user_logged_in, dispatch_uid="drop_login_links")
def drop_login_links_on_login(sender: type[User], user: User, **kwargs) -> None:
    drop_login_links(user)
