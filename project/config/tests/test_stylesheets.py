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

    assert imports[0] == "tokens.css"
    assert [name for name in imports if not (CSS / name).is_file()] == []


def test_no_mono_font_anywhere():
    files = [*CSS.rglob("*.css"), *PROJECT.rglob("templates/**/*.html")]

    assert [
        f.name for f in files if "mono" in f.read_text(encoding="utf-8").lower()
    ] == []


# a length written as a number, such as 0.5rem, 2px or -0.03em
LENGTH = re.compile(r"(?<![\w.#-])-?(?:\d+\.?\d*|\.\d+)(?:px|rem|em)\b")


def test_sizes_only_in_tokens_css():
    """Sizes come from tokens.css; a media query's width is the one exception,
    since a custom property cannot stand in a media condition."""
    found = []
    for path in sorted(CSS.rglob("*.css")):
        if path.name == "tokens.css":
            continue
        text = re.sub(
            r"/\*.*?\*/",  # comments out, their lines kept so numbers stay right
            lambda m: "\n" * m.group().count("\n"),
            path.read_text(encoding="utf-8"),
            flags=re.S,
        )
        for number, line in enumerate(text.splitlines(), 1):
            if not line.lstrip().startswith("@media") and LENGTH.search(line):
                found.append(
                    f"{path.relative_to(CSS).as_posix()}:{number}: {line.strip()}"
                )

    assert found == []


def test_every_form_control_takes_the_page_face_and_ink():
    """Browsers give controls their own small system font; one rule in base.css
    hands them the page's, so no form's own rule has to remember it."""
    rule = re.search(
        r"^:is\(button, input, select, textarea\) \{(.*?)\}",
        (CSS / "base.css").read_text(encoding="utf-8"),
        flags=re.S | re.M,
    )

    assert rule, "base.css has no rule for every form control"
    assert re.findall(r"(color|font): inherit;", rule.group(1)) == ["color", "font"]


def test_the_screen_reader_only_class_is_a_base_rule():
    """Every page uses it, not only those with prints."""
    found = [
        path.relative_to(CSS).as_posix()
        for path in sorted(CSS.rglob("*.css"))
        if re.search(r"^\.visually-hidden \{", path.read_text(encoding="utf-8"), re.M)
    ]

    assert found == ["base.css"]
