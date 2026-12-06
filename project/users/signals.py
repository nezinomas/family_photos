from django.contrib.auth.signals import user_logged_in
from django.dispatch import receiver

from .models import User
from .services.login_links import LoginLinkDrop


@receiver(user_logged_in, dispatch_uid="drop_login_links")
def drop_login_links_on_login(sender: type[User], user: User, **kwargs) -> None:
    LoginLinkDrop.run(user)
