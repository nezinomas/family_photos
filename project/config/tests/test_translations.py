import re
from pathlib import Path

from django.conf import settings

CATALOG = Path(settings.LOCALE_PATHS[0]) / "lt" / "LC_MESSAGES" / "django.po"


def test_every_message_with_a_placeholder_is_checked_as_python_format():
    """The flag has compilemessages check that a translation keeps every
    %(name)s; makemessages adds it, an entry added by hand must too."""
    entries = CATALOG.read_text(encoding="utf-8").split("\n\n")

    # the msgid's lines, a long one's continuation lines included
    msgids = [entry.partition("msgstr")[0] for entry in entries]
    unflagged = [
        msgid.strip()
        for msgid in msgids
        if re.search(r"%\(\w+\)s", msgid) and "python-format" not in msgid
    ]

    assert unflagged == []
