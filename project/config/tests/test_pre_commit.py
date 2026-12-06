import subprocess
from pathlib import Path

import pytest

HOOKS = Path(__file__).resolve().parents[3] / ".githooks"
REFUSED = "Family data must not be committed"


def git(repo: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", "-C", str(repo), *args], capture_output=True, encoding="utf-8"
    )


def new_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q")
    git(repo, "config", "user.name", "test")
    git(repo, "config", "user.email", "test@example.com")
    git(repo, "config", "core.hooksPath", HOOKS.as_posix())
    return repo


def stage(repo: Path, name: str, content: bytes = b"# x\n") -> None:
    path = repo / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    assert git(repo, "add", "-f", name).returncode == 0


def commit(tmp_path: Path, name: str, content: bytes = b"# x\n"):
    repo = new_repo(tmp_path)
    stage(repo, name, content)
    return git(repo, "commit", "-q", "-m", "x")


FAMILY_DATA = [
    "x.jpg",
    "photos/X.JPG",
    "Šeima/Ona Žemaitė.jpg",
    "Šeima/manifest.csv",
    "a.HEIC",
    "b.tiff",
    "c.webp",
    "d.bmp",
    "e.heif",
    "f.avif",
    "g.dng",
    "h.pdf",
    "i.mp4",
    "j.MOV",
    "sub/manifest.csv",
    ".conf",
    ".conf.bak",
    "archive.zip",
    "bundle.tgz",
    "bundle.tar.gz",
    "k.7z",
    "l.rar",
    ".plans/photos-v1.md",
]


@pytest.mark.parametrize("name", FAMILY_DATA)
def test_family_data_is_refused(tmp_path, name):
    result = commit(tmp_path, name)

    assert result.returncode != 0
    assert REFUSED in result.stderr


def test_binary_under_any_name_is_refused(tmp_path):
    result = commit(tmp_path, "notes.txt", b"\x00\xff\xd8 renamed photo")

    assert REFUSED in result.stderr


def test_compiled_translations_pass(tmp_path):
    result = commit(tmp_path, "project/locale/lt/LC_MESSAGES/django.mo", b"\x00\xde")

    assert result.returncode == 0


@pytest.mark.parametrize(
    "name",
    ["project/static/img/a.png", ".conf___TEMPLATE", "README.md", "my notes/a b.py"],
)
def test_code_and_site_images_pass(tmp_path, name):
    assert commit(tmp_path, name).returncode == 0


def push(tmp_path: Path, name: str):
    remote = tmp_path / "remote.git"
    git(tmp_path, "init", "-q", "--bare", str(remote))
    repo = new_repo(tmp_path)
    stage(repo, "README.md")
    stage(repo, name)
    git(repo, "commit", "-q", "--no-verify", "-m", "x")
    return git(repo, "push", "-q", str(remote), "HEAD:refs/heads/master")


def test_push_refuses_family_data_committed_without_the_hook(tmp_path):
    result = push(tmp_path, "Šeima/a.jpg")

    assert result.returncode != 0
    assert REFUSED in result.stderr


def test_push_of_code_passes(tmp_path):
    assert push(tmp_path, "notes.md").returncode == 0
