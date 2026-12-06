from django.contrib.auth.signals import user_logged_in
from django.dispatch import receiver

from .services.login_links import drop_login_links


@receiver(user_logged_in, dispatch_uid="drop_login_links")
def drop_login_links_on_login(sender, user, **kwargs):
    drop_login_links(user)
