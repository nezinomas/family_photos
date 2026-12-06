from ..models import User


def give_password(user: User, password: str) -> dict[str, str]:
    """Set the user's password; the credentials client.login takes."""
    user.set_password(password)
    user.save(update_fields=["password"])
    return {"username": user.username, "password": password}
