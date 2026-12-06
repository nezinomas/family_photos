import re
from pathlib import Path

from django.conf import settings
from django.urls import reverse

CSS = Path(settings.STATICFILES_DIRS[0]) / "css"
PROJECT = Path(settings.STATICFILES_DIRS[0]).parent


def test_the_base_page_links_main_css(client):
    content = client.get(reverse("users:login")).content.decode()

    assert 'href="/static/css/main.css"' in content


def test_every_file_main_css_imports_exists():
    imports = re.findall(r'@import url\("([^"]+)"\)', (CSS / "main.css").read_text())

    assert imports
    assert [name for name in imports if not (CSS / name).is_file()] == []


def test_no_mono_font_anywhere():
    files = [*CSS.rglob("*.css"), *PROJECT.rglob("templates/**/*.html")]

    assert [
        f.name for f in files if "mono" in f.read_text(encoding="utf-8").lower()
    ] == []
