"""How production sends mail; settings/production.py reads it."""


def mail_server(email: dict) -> dict:
    """The SMTP options from `.conf`'s [email]. With no `user` the mail goes, with no
    login and no TLS, to a server that needs neither: the one on this machine. With a
    `user`, always over TLS, so the password never travels in the open."""
    user = email.get("user", "")
    # 465 speaks TLS from the first byte; any other port starts plain, upgrades
    ssl = email["port"] == 465
    return {
        "host": email["host"],
        "port": email["port"],
        "username": user,
        "password": email.get("password", ""),
        "use_ssl": ssl,
        "use_tls": bool(user) and not ssl,
        "timeout": 30,
    }
