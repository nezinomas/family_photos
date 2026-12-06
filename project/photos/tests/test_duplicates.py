import io
import re

import pytest
from django.core.management import call_command
from django.db import connection
from django.test import override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone
from hypothesis import example, given, settings
from hypothesis import strategies as st
from PIL import Image

from ..models import Comment, Photo
from ..services.archive_import import ArchiveImport
from ..services.duplicates import FrontIndex, Lookalikes, closest, difference_hash
from ..services.photo_merge import PhotoMerge
from . import archive
from .factories import (
    CommentFactory,
    PersonFactory,
    PhotoFactory,
    PlaceFactory,
    RevisionFactory,
    TagFactory,
)
from .helpers import merge

pytestmark = pytest.mark.django_db


def import_scenes(root, scenes: dict[int, tuple[int, float]]):
    """Import photos whose fronts are made-up scenes: number → (seed, scale)."""
    archive.build(root, [archive.row(number) for number in scenes])
    for number, (seed, scale) in scenes.items():
        archive.scene(root / "enhanced" / f"{number:04d}_front.jpg", seed, scale)
    return ArchiveImport.run(root, archive.NOW)


def hash_of(seed, scale=1.0, tmp_path=None):
    path = archive.scene(tmp_path / f"{seed}-{scale}.jpg", seed, scale)
    with Image.open(path) as img:
        return difference_hash(img)


# the hash


def test_the_hash_keeps_whether_each_grey_pixel_is_brighter_than_its_right():
    # 9x8 already: even rows darken to the right (8 ones), odd rows lighten (8 zeros)
    falling, rising = bytes(range(250, 160, -10)), bytes(range(10, 100, 10))
    grid = Image.frombytes("L", (9, 8), (falling + rising) * 4)

    assert difference_hash(grid) == "ff00ff00ff00ff00"


def test_a_front_gets_the_hash_of_its_scan(tmp_path):
    import_scenes(tmp_path / "a", {1: (1, 1.0)})

    assert Photo.objects.get().front_hash == hash_of(1, tmp_path=tmp_path)


def test_a_photo_without_a_front_has_no_hash(tmp_path):
    rows = [archive.row(4, front="", status="back without front")]
    ArchiveImport.run(archive.build(tmp_path / "a", rows), archive.NOW)

    assert Photo.objects.get().front_hash == ""


def test_the_hash_is_recomputed_when_a_reimport_replaces_the_front(tmp_path):
    root = tmp_path / "a"
    import_scenes(root, {1: (1, 1.0)})
    first = Photo.objects.get().front_hash

    archive.scene(root / "enhanced" / "0001_front.jpg", seed=2)
    ArchiveImport.run(root, archive.NOW)

    assert Photo.objects.get().front_hash not in ("", first)


def test_hash_fronts_fills_photos_imported_before_hashes(tmp_path, media_root):
    import_scenes(tmp_path / "a", {1: (1, 1.0)})
    imported = Photo.objects.get().front_hash
    Photo.objects.update(front_hash="")

    call_command("hash_fronts")

    assert Photo.objects.get().front_hash == imported


# the warning


def test_importing_a_smaller_copy_of_a_front_warns_it_looks_like_that_photo(
    tmp_path,
):
    report = import_scenes(tmp_path / "a", {1: (1, 1.0), 2: (1, 0.9)})

    assert "0002: Panaši į 0001" in report.notices()


def test_a_copy_imported_later_looks_like_the_photo_already_there(tmp_path):
    import_scenes(tmp_path / "a", {1: (1, 1.0)})

    report = import_scenes(tmp_path / "b", {2: (1, 0.9)})

    assert "0002: Panaši į 0001" in report.notices()


def test_unrelated_photos_give_no_warning(tmp_path):
    report = import_scenes(tmp_path / "a", {1: (1, 1.0), 2: (2, 1.0), 3: (3, 1.0)})

    assert not [n for n in report.notices() if "Panaši" in n]


def test_a_hidden_photo_is_not_named_as_a_lookalike(tmp_path):
    import_scenes(tmp_path / "a", {1: (1, 1.0)})
    Photo.objects.update(hidden_at="2026-12-01T00:00Z")

    report = import_scenes(tmp_path / "b", {2: (1, 0.9)})

    assert not [n for n in report.notices() if "Panaši" in n]


def test_a_replaced_front_that_now_looks_like_another_is_named(tmp_path):
    root = tmp_path / "a"
    import_scenes(root, {1: (1, 1.0), 2: (2, 1.0)})
    archive.scene(root / "enhanced" / "0002_front.jpg", seed=1, scale=0.9)

    report = ArchiveImport.run(root, archive.NOW)

    assert "0002: Panaši į 0001" in report.notices()


def test_a_hidden_photo_given_a_new_front_is_not_named_as_a_lookalike(tmp_path):
    root = tmp_path / "a"
    import_scenes(root, {1: (1, 1.0)})
    Photo.objects.update(hidden_at="2026-12-01T00:00Z")
    archive.build(root, [archive.row(1), archive.row(2)])
    archive.scene(root / "enhanced" / "0001_front.jpg", seed=3)
    archive.scene(root / "enhanced" / "0002_front.jpg", seed=3, scale=0.9)

    report = ArchiveImport.run(root, archive.NOW)

    assert not [n for n in report.notices() if "Panaši" in n]


def test_the_photo_page_tells_an_administrator_which_photo_it_looks_like(
    staff_client, tmp_path
):
    front_hash = hash_of(5, tmp_path=tmp_path)
    PhotoFactory(number=1, front_hash=front_hash)
    PhotoFactory(number=2, front_hash=hash_of(5, 0.9, tmp_path=tmp_path))
    PhotoFactory(number=3, front_hash=hash_of(6, tmp_path=tmp_path))

    staff_page = staff_client.get(reverse("photos:photo", args=[2])).content.decode()

    link = f'<a class="photo__lookalike" href="{reverse("photos:photo", args=[1])}">'
    assert f"{link}Panaši į 0001</a>" in staff_page
    merge = reverse("photos:photo_merge", args=[2])
    assert f'href="{merge}">Sujungti su…</a>' in staff_page


def test_members_are_not_told_about_lookalikes(client, member, tmp_path):
    PhotoFactory(number=1, front_hash=hash_of(5, tmp_path=tmp_path))
    PhotoFactory(number=2, front_hash=hash_of(5, 0.9, tmp_path=tmp_path))
    client.force_login(member)

    page = client.get(reverse("photos:photo", args=[2])).content.decode()

    assert "Panaši į" not in page


# the merge


def test_merging_moves_tags_comments_and_revisions_and_hides_the_duplicate(
    staff_client, staff
):
    kept = PhotoFactory(number=1)
    other = PhotoFactory(number=2)
    TagFactory(photo=kept, person__name="Ona", position_note="")
    TagFactory(photo=other, person__name="Ona", position_note="kairėje")
    TagFactory(photo=other, person__name="Jonas", position_note="")
    CommentFactory(photo=other)
    RevisionFactory(photo=other, snapshot={"year": None})

    response = merge(staff_client, 2, kept=1)

    assert response.status_code == 302
    assert response["Location"] == reverse("photos:photo", args=[1])
    assert sorted(kept.tags.values_list("person__name", "position_note")) == [
        ("Jonas", ""),
        ("Ona", "kairėje"),
    ]
    assert Comment.objects.get().photo == kept
    assert not other.revisions.exists()
    assert kept.revisions.filter(snapshot={"year": None}).exists()
    assert kept.revisions.filter(author=staff).exists()
    other.refresh_from_db()
    assert other.hidden_at is not None
    assert Photo.objects.count() == 2


def test_the_kept_photos_note_wins(staff_client):
    kept = PhotoFactory(number=1)
    TagFactory(photo=kept, person__name="Ona", position_note="centre")
    TagFactory(photo=PhotoFactory(number=2), person__name="Ona", position_note="kairė")

    merge(staff_client, 2, kept=1)

    assert list(kept.tags.values_list("position_note", flat=True)) == ["centre"]


def test_the_merge_screen_offers_the_lookalike(staff_client, tmp_path):
    PhotoFactory(number=1, front_hash=hash_of(5, tmp_path=tmp_path))
    PhotoFactory(number=2, front_hash=hash_of(5, 0.9, tmp_path=tmp_path))

    response = staff_client.get(reverse("photos:photo_merge", args=[2]))

    content = response.content.decode()
    assert "Sujungti su" in content
    assert re.search(r'<input type="number" name="kept" value="1"', content)


REFUSED = "Įrašykite kitos nuotraukos, kurią mato nariai, numerį."


def refused(response) -> tuple[int, bool]:
    return response.status_code, REFUSED in response.content.decode()


@pytest.mark.parametrize("kept", ["2", "99", "abc"])
def test_a_photo_merges_only_into_another_existing_photo(staff_client, kept):
    PhotoFactory(number=2)

    response = merge(staff_client, 2, kept=kept)

    assert refused(response) == (400, True)
    assert Photo.objects.get().hidden_at is None


def test_a_merge_needs_the_number_of_the_photo_kept(staff_client):
    PhotoFactory(number=2)

    response = merge(staff_client, 2, kept="")

    assert (
        response.status_code,
        "Šis laukas yra privalomas" in response.content.decode(),
    ) == (400, True)
    assert Photo.objects.get().hidden_at is None


def test_a_photo_does_not_merge_into_a_hidden_one(staff_client):
    PhotoFactory(number=1, hidden_at="2026-12-01T00:00Z")
    PhotoFactory(number=2)

    assert refused(merge(staff_client, 2, kept=1)) == (400, True)


def test_a_member_gets_403_on_merge(member_client):
    PhotoFactory(number=1)
    PhotoFactory(number=2)

    assert merge(member_client, 2, kept=1).status_code == 403
    assert member_client.get(reverse("photos:photo_merge", args=[2])).status_code == 403
    assert Photo.objects.filter(hidden_at__isnull=False).count() == 0


def test_a_merge_with_no_new_tags_keeps_the_moved_history_under_its_own_entry(
    staff_client, staff
):
    kept = PhotoFactory(number=1, year=1956)
    other = PhotoFactory(number=2)
    RevisionFactory(photo=other, snapshot={"year": 1960})

    merge(staff_client, 2, kept=1)

    newest, moved = kept.revisions.all()
    assert (newest.author, newest.snapshot["year"]) == (staff, 1956)
    assert moved.snapshot == {"year": 1960}


def test_a_shown_photo_does_not_merge_into_one_members_cannot_see(staff_client):
    PhotoFactory(number=1, published=False)
    PhotoFactory(number=2)

    assert refused(merge(staff_client, 2, kept=1)) == (400, True)


def test_a_hidden_photo_is_not_merged_again(staff_client):
    PhotoFactory(number=1)
    hidden_at = "2026-12-01T00:00Z"
    other = PhotoFactory(number=2, hidden_at=hidden_at)
    CommentFactory(photo=other)

    response = merge(staff_client, 2, kept=1)

    assert response["Location"] == reverse("photos:photo_merge", args=[2])
    assert Comment.objects.get().photo == other


def test_the_duplicates_details_fill_what_the_kept_photo_lacks(staff_client):
    kept = PhotoFactory(number=1, description="Vestuvės")
    PhotoFactory(
        number=2, year=1962, year_precision="about", place=PlaceFactory(name="Biržai")
    )

    merge(staff_client, 2, kept=1)

    kept.refresh_from_db()
    assert (kept.year, kept.year_precision, kept.place.name, kept.description) == (
        1962,
        "about",
        "Biržai",
        "Vestuvės",
    )


def test_an_unpublished_photo_merges_into_another_unpublished_one(staff_client):
    PhotoFactory(number=1, published=False)
    PhotoFactory(number=2, published=False)

    response = merge(staff_client, 2, kept=1)

    assert response["Location"] == reverse("photos:photo", args=[1])
    assert Photo.objects.get(number=2).hidden_at is not None


def test_photo_0000_is_a_lookalike_like_any_other():
    PhotoFactory(number=0, front_hash="0" * 16)
    photo = PhotoFactory(number=5, front_hash="0" * 16)

    assert Lookalikes.run(photo) == [0]


def test_asking_the_index_leaves_it_as_it_was():
    index = FrontIndex([(1, "0" * 16)])
    before = dict(index.buckets)

    index.like("f" * 16, 2)
    index.remove(3)

    assert index.buckets == before


def test_a_photo_without_a_front_hash_looks_like_nothing():
    assert closest(9, "", [(1, "0" * 16)]) == []


def test_the_settings_say_how_far_apart_lookalikes_may_be(settings):
    settings.DUPLICATE_THRESHOLD = 0

    assert closest(9, "0" * 16, [(1, "0" * 15 + "1"), (2, "0" * 16)]) == [2]


def test_a_merge_costs_the_same_for_2_shared_people_as_for_6(staff):
    def count(shared: int) -> int:
        kept, other = PhotoFactory(), PhotoFactory()
        for n in range(shared):
            person = PersonFactory(name=f"Asmuo {shared} {n}")
            TagFactory(photo=kept, person=person)
            TagFactory(photo=other, person=person, position_note="kairėje")
        with CaptureQueriesContext(connection) as queries:
            PhotoMerge.run(kept, other, staff, timezone.now())
        return len(queries)

    assert count(2) == count(6)


def test_hash_fronts_names_a_photo_whose_front_file_is_gone(media_root):
    PhotoFactory(number=3, front_hash="")
    err = io.StringIO()

    call_command("hash_fronts", stderr=err, stdout=io.StringIO())

    assert err.getvalue() == "0003: no file photos/0003/front.jpg\n"


def test_hash_fronts_costs_the_same_queries_for_2_photos_as_for_6(tmp_path, media_root):
    def count(photos: int) -> int:
        import_scenes(
            tmp_path / f"a{photos}",
            {n: (n, 1.0) for n in range(1, photos + 1)},
        )
        Photo.objects.update(front_hash="")
        with CaptureQueriesContext(connection) as queries:
            call_command("hash_fronts", stdout=io.StringIO())
        Photo.objects.all().delete()
        return len(queries)

    assert count(2) == count(6)


def test_hash_fronts_names_a_front_that_is_no_image_and_hashes_the_rest(
    tmp_path, media_root
):
    import_scenes(tmp_path / "a", {1: (1, 1.0)})
    PhotoFactory(number=2, front="photos/0002/front.jpg", front_hash="")
    (media_root / "photos/0002").mkdir(parents=True)
    (media_root / "photos/0002/front.jpg").write_bytes(b"not a jpeg")
    Photo.objects.update(front_hash="")
    err = io.StringIO()

    call_command("hash_fronts", stderr=err, stdout=io.StringIO())

    assert err.getvalue() == "0002: not an image photos/0002/front.jpg\n"
    assert Photo.objects.get(number=1).front_hash != ""


@settings(max_examples=200)
@given(
    hashes=st.lists(st.integers(0, 2**64 - 1), max_size=30),
    near=st.lists(st.integers(0, 63), max_size=12),
    most=st.integers(0, 64),
)
@example(hashes=[0, 1, 3], near=[], most=1)
@example(hashes=[0, 2**64 - 1], near=[], most=64)
def test_the_index_finds_every_front_a_full_comparison_finds(hashes, near, most):
    # a front a few bits from the first, so near ones are not left to chance
    if hashes:
        nearby = hashes[0]
        for bit in near:
            nearby ^= 1 << bit
        hashes.append(nearby)
    fronts = [(number, f"{value:016x}") for number, value in enumerate(hashes, 1)]
    with override_settings(DUPLICATE_THRESHOLD=most):
        index = FrontIndex(fronts)
        found = {number: index.like(front, number) for number, front in fronts}

    def near_by_hand(number, value):
        gaps = [
            ((value ^ other).bit_count(), n)
            for n, other in enumerate(hashes, 1)
            if n != number and (value ^ other).bit_count() <= most
        ]
        return [n for _, n in sorted(gaps)]

    assert found == {n: near_by_hand(n, value) for n, value in enumerate(hashes, 1)}
