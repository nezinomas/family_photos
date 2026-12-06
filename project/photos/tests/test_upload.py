import io
import re
import struct

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from PIL import Image
from pillow_heif import register_heif_opener

from ..forms import MultipleFileField
from ..models import UPLOADS_BATCH, Batch, Photo
from ..services import photo_file
from ..services.archive_import import ArchiveImport
from . import archive
from .factories import PhotoFactory
from .helpers import DATE_TAKEN, EXIF_IFD, GPS, jpeg, stored

pytestmark = pytest.mark.django_db

register_heif_opener()

ORIENTATION = 0x0112
ARTIST = 0x013B
OWNER_NAME = 0xA430
BODY_SERIAL = 0xA431
LENS_SERIAL = 0xA435
MAKER_NOTE = 0x927C
COPYRIGHT = 0x8298
CAMERA_SERIAL = 0xC62F
WINDOWS_COMMENT = 0x9C9C
UNIQUE_ID = 0xA420
WINDOWS_AUTHOR = 0x9C9D


def heic(colour="blue") -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (640, 480), colour).save(out, "HEIF")
    return out.getvalue()


def upload(client, front: bytes, name="IMG_0001.jpg", back: bytes = b"", **fields):
    data = {"front": SimpleUploadedFile(name, front), **fields}
    if back:
        data["back"] = SimpleUploadedFile("back.jpg", back)
    return client.post(reverse("photos:upload"), data)


def files_under(root) -> list:
    return [path for path in root.rglob("*") if path.is_file()]


def test_a_member_uploads_a_jpeg_and_gets_the_first_upload_number(member_client):
    response = upload(member_client, jpeg())

    photo = Photo.objects.get()
    assert photo.number == 9001
    assert response.status_code == 302
    assert response["Location"] == reverse("photos:photo_edit", args=[9001])
    assert photo.source == Photo.Source.UPLOAD
    assert photo.status == Photo.Status.FRONT_ONLY
    assert photo.front.name == "photos/9001/front.jpg"
    assert all([photo.front_web, photo.front_thumb, photo.front_hash])
    assert (photo.web_width, photo.web_height) == (800, 600)


def test_uploads_are_shown_at_once_in_the_members_batch(member_client):
    upload(member_client, jpeg())

    photo = Photo.objects.get()
    assert (photo.published, photo.hidden_at, bool(photo.shown_at)) == (
        True,
        None,
        True,
    )
    assert photo.batch == Batch.objects.get(number=UPLOADS_BATCH)
    page = member_client.get(reverse("photos:photo", args=[9001])).content.decode()
    assert "Nuotrauka 9001</h1>" in page


def test_the_next_upload_takes_the_next_number(member_client):
    PhotoFactory(number=12)
    upload(member_client, jpeg("red"))
    upload(member_client, jpeg("green"))

    assert list(Photo.objects.values_list("number", flat=True)) == [12, 9001, 9002]
    assert Batch.objects.filter(number=UPLOADS_BATCH).count() == 1


def test_a_number_taken_meanwhile_is_counted_again(member_client, meanwhile):
    def rival() -> None:
        # another member's upload, 9001; get_or_create, as the failed save's
        # rollback takes it out and the second count must find it again
        Photo.objects.filter(number=9001).exists() or PhotoFactory(
            number=9001, source=Photo.Source.PHONE
        )

    # it lands after this upload counted, before it saves ...
    meanwhile("INSERT INTO photos_photo (", rival)
    # ... and stands when it counts again
    meanwhile("SELECT MAX(photos_photo.number)", rival, nth=2)

    response = upload(member_client, jpeg())

    assert response.status_code == 302
    assert list(Photo.objects.values_list("number", "source")) == [
        (9001, "phone"),
        (9002, "upload"),
    ]


def test_a_front_and_a_back_make_a_photo_that_flips(member_client):
    upload(member_client, jpeg("red"), back=jpeg("white"))

    photo = Photo.objects.get()
    assert photo.status == Photo.Status.OK
    assert photo.back.name == "photos/9001/back.jpg"
    assert photo.flips


def test_a_heic_front_is_stored_as_jpeg(member_client):
    upload(member_client, heic(), name="IMG_0002.HEIC")

    photo = Photo.objects.get()
    assert photo.front.name == "photos/9001/front.jpg"
    with Image.open(io.BytesIO(stored(photo))) as img:
        assert img.format == "JPEG"
        assert img.size == (640, 480)


def test_a_file_over_7_mb_is_refused_and_nothing_is_written(member_client, media_root):
    big = jpeg() + b"\0" * (7 * 1024 * 1024 + 512 * 1024)

    response = upload(member_client, big)

    assert response.status_code == 200
    assert "Failas didesnis nei 7 MB." in response.content.decode()
    assert not Photo.objects.exists()
    assert files_under(media_root) == []


@pytest.mark.parametrize(
    "content",
    [b"Ne nuotrauka, tik tekstas.\n", b"\xff\xd8\xff\xe0 broken"],
    ids=["text", "broken-jpeg"],
)
def test_a_file_that_is_not_a_photo_is_refused(member_client, media_root, content):
    response = upload(member_client, content, name="nuotrauka.jpg")

    assert response.status_code == 200
    assert "Tai ne nuotraukos failas." in response.content.decode()
    assert files_under(media_root) == []


def test_a_png_is_refused(member_client):
    out = io.BytesIO()
    Image.new("RGB", (10, 10)).save(out, "PNG")

    response = upload(member_client, out.getvalue(), name="a.jpg")

    assert "Tai ne nuotraukos failas." in response.content.decode()


def test_a_decompression_bomb_is_refused(member_client, monkeypatch):
    # a real bomb is too big for a test; the limit is lowered instead
    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", 1000)

    response = upload(member_client, jpeg(size=(800, 600)))

    assert "Tai ne nuotraukos failas." in response.content.decode()
    assert not Photo.objects.exists()


def test_a_bad_back_refuses_the_whole_upload(member_client, media_root):
    response = upload(member_client, jpeg(), back=b"tekstas")

    assert "Tai ne nuotraukos failas." in response.content.decode()
    assert files_under(media_root) == []


def test_the_stored_original_carries_no_location(member_client):
    sent = jpeg(gps=True, xmp=b'<x:xmpmeta exif:GPSLatitude="54,41.2N"/>')

    upload(member_client, sent)

    kept = stored(Photo.objects.get())
    with Image.open(io.BytesIO(kept)) as img:
        exif = img.getexif()
        assert GPS not in exif
        assert exif.get_ifd(EXIF_IFD)[DATE_TAKEN] == "1975:06:01 12:00:00"
        pixels = img.tobytes()
    assert b"GPSLatitude" not in kept
    with Image.open(io.BytesIO(sent)) as img:
        assert img.tobytes() == pixels


def test_a_second_image_after_the_first_is_dropped(member_client):
    # phones append a preview or depth image after the photo (MPO); it has its own EXIF
    upload(member_client, jpeg() + jpeg(gps=True))

    kept = stored(Photo.objects.get())
    assert kept.count(b"\xff\xd8") == 1
    assert kept.endswith(b"\xff\xd9")


def test_a_heic_keeps_no_location(member_client):
    exif = Image.Exif()
    exif[GPS] = {1: "N", 2: (54.0, 41.0, 12.0)}
    out = io.BytesIO()
    Image.new("RGB", (64, 48), "blue").save(out, "HEIF", exif=exif.tobytes())

    upload(member_client, out.getvalue(), name="IMG.HEIC")

    with Image.open(io.BytesIO(stored(Photo.objects.get()))) as img:
        assert GPS not in img.getexif()


def test_a_phone_photo_is_marked_not_a_scan(member_client):
    upload(member_client, jpeg(), phone="on")

    photo = Photo.objects.get()
    assert photo.source == Photo.Source.PHONE
    page = member_client.get(reverse("photos:photo", args=[9001])).content.decode()
    assert "neskenuota" in page


def test_a_scanned_upload_is_not_marked(member_client):
    upload(member_client, jpeg())

    page = member_client.get(reverse("photos:photo", args=[9001])).content.decode()
    assert "neskenuota" not in page


def test_a_lookalike_the_member_can_see_is_named(member_client):
    upload(member_client, jpeg("red"))

    response = upload(member_client, jpeg("red"))

    messages = [str(m) for m in response.wsgi_request._messages]
    assert messages == ["Panaši į 9001"]


def test_a_hidden_lookalike_stays_unnamed(member_client):
    upload(member_client, jpeg("red"))
    Photo.objects.filter(number=9001).update(published=False)

    response = upload(member_client, jpeg("red"))

    assert list(response.wsgi_request._messages) == []


@pytest.mark.parametrize("page", ["photos:gallery", "users:profile"])
def test_every_page_offers_the_upload_in_the_header(member_client, page):
    content = member_client.get(reverse(page)).content.decode()

    assert 'class="site-upload"' in content
    assert f'href="{reverse("photos:upload")}"' in content
    assert "Įkelti nuotraukas" in content


def test_the_gallery_no_longer_has_its_own_upload_button(member_client):
    content = member_client.get(reverse("photos:gallery")).content.decode()

    assert "gallery-actions" not in content
    assert "Įkelti nuotrauką" not in content


def test_the_upload_page_does_not_offer_itself(member_client):
    content = member_client.get(reverse("photos:upload")).content.decode()

    assert 'class="site-upload"' not in content


def test_the_header_has_one_link_home(member_client):
    content = member_client.get(reverse("users:profile")).content.decode()

    assert content.count(f'href="{reverse("photos:gallery")}"') == 1


def test_the_upload_page_asks_for_the_front(member_client):
    content = member_client.get(reverse("photos:upload")).content.decode()

    assert 'enctype="multipart/form-data"' in content
    assert "Nufotografuota telefonu" in content


def test_a_visitor_is_sent_to_log_in(client):
    response = upload(client, jpeg())

    assert response.status_code == 302
    assert not Photo.objects.exists()


def test_a_later_import_does_not_replace_an_upload(member_client, tmp_path):
    upload(member_client, jpeg("red"))
    before = stored(Photo.objects.get())
    root = archive.build(tmp_path / "a", [archive.row(9001)])

    report = ArchiveImport.run(root, archive.NOW)

    assert report.not_replaced == [9001]
    assert stored(Photo.objects.get()) == before


def test_the_uploads_batch_is_named_for_administrators(member_client, staff_client):
    upload(member_client, jpeg())

    review = staff_client.get(reverse("photos:review")).content.decode()
    batch = staff_client.get(
        reverse("photos:batch", args=[UPLOADS_BATCH])
    ).content.decode()

    assert "Narių įkeltos" in review
    assert '<h1 class="page-title">Narių įkeltos</h1>' in batch
    assert "Skenuota" not in batch


def test_exif_too_big_for_a_segment_keeps_only_the_orientation():
    exif = Image.Exif()
    exif[0x0112] = 6
    exif[0x010E] = "x" * 70_000  # a description no JPEG segment can hold
    exif[GPS] = {1: "N"}

    kept = Image.Exif()
    kept.load(photo_file.exif_without_names(exif))

    assert dict(kept) == {0x0112: 6}


def test_the_stored_exif_is_readable_by_other_software(member_client):
    upload(member_client, jpeg(gps=True))

    kept = stored(Photo.objects.get())
    at = kept.index(b"\xff\xe1")
    # the TIFF header right after "Exif\0\0", as the EXIF standard puts it
    assert kept[at + 4 : at + 12] in (b"Exif\0\0MM", b"Exif\0\0II")


def test_an_exif_that_cannot_be_read_is_dropped_not_refused(member_client, monkeypatch):
    # what a maker's odd EXIF raises inside Pillow (found by flipping bytes)
    def odd(self, *args):
        raise struct.error("required argument is not an integer")

    sent = jpeg(gps=True)
    monkeypatch.setattr(Image.Exif, "tobytes", odd)

    response = upload(member_client, sent)

    assert response.status_code == 302
    assert b"Exif" not in stored(Photo.objects.get())


def test_a_photo_over_52_megapixels_is_refused(member_client, settings):
    settings.PHOTO_MAX_PIXELS = 800 * 600 - 1

    response = upload(member_client, jpeg(size=(800, 600)))

    assert "Tai ne nuotraukos failas." in response.content.decode()


def test_files_left_by_a_failed_upload_do_not_show(member_client, media_root):
    stale = media_root / "photos" / "9001"
    stale.mkdir(parents=True)
    (stale / "back_web.jpg").write_bytes(jpeg("black"))

    upload(member_client, jpeg())

    assert not (stale / "back_web.jpg").exists()
    assert (stale / "front.jpg").exists()


def test_an_unknown_segment_is_left_out(member_client):
    sent = jpeg()
    # JPG0, a marker no image needs, holding text
    odd = b"\xff\xf0" + (2 + 9).to_bytes(2, "big") + b"Kaunas 54"
    upload(member_client, sent[:2] + odd + sent[2:])

    assert b"Kaunas 54" not in stored(Photo.objects.get())


def test_the_stored_original_names_no_camera_or_owner(member_client):
    exif = Image.Exif()
    exif[ORIENTATION] = 6
    exif[ARTIST] = "Jonas Example"
    exif[WINDOWS_AUTHOR] = "Jonas Example".encode("utf-16-le")
    exif[COPYRIGHT] = "Jonas Example"
    exif[CAMERA_SERIAL] = "SN123456789"
    exif[WINDOWS_COMMENT] = "Jonas Example".encode("utf-16-le")
    exif[EXIF_IFD] = {
        DATE_TAKEN: "1975:06:01 12:00:00",
        OWNER_NAME: "Jonas Example",
        BODY_SERIAL: "SN123456789",
        UNIQUE_ID: "UID0123456789abcdef",
        LENS_SERIAL: "LN987654321",
        MAKER_NOTE: b"MAKERSN123456789",
    }
    out = io.BytesIO()
    Image.new("RGB", (64, 48), "red").save(out, "JPEG", exif=exif.tobytes())

    upload(member_client, out.getvalue())

    kept = stored(Photo.objects.get())
    traces = [b"Jonas", b"SN123456789", b"LN987654321", b"MAKERSN", b"UID0123"]
    traces.append("Jonas".encode("utf-16-le"))
    assert [text for text in traces if text in kept] == []
    with Image.open(io.BytesIO(kept)) as img:
        exif = img.getexif()
        assert exif[ORIENTATION] == 6
        assert exif.get_ifd(EXIF_IFD)[DATE_TAKEN] == "1975:06:01 12:00:00"


def test_exif_too_big_without_an_orientation_keeps_nothing():
    exif = Image.Exif()
    exif[0x010E] = "x" * 70_000  # a description no JPEG segment can hold

    kept = Image.Exif()
    kept.load(photo_file.exif_without_names(exif))

    assert dict(kept) == {}


@pytest.mark.parametrize(
    ("data", "error"),
    [
        (b"GIF89a", "no JPEG start"),
        (b"\xff\xd8\x00\x00", "no marker"),
        (b"\xff\xd8\xff\xdb\x00\x10ab", "cut short"),
    ],
)
def test_a_broken_jpeg_is_refused(data, error):
    with pytest.raises(ValueError, match=error):
        photo_file.jpeg_without_location(data)


def test_a_fill_byte_is_dropped_and_a_standalone_marker_kept():
    sent = jpeg()
    # a fill byte, then TEM, a marker with no length
    kept = photo_file.jpeg_without_location(sent[:2] + b"\xff\xff\x01" + sent[2:])

    assert kept.startswith(b"\xff\xd8\xff\x01\xff")


def test_a_scan_runs_past_stuffed_bytes_and_restart_markers():
    scan = b"\xff\xda\x00\x04ab" + b"\x12\xff\x00\x34\xff\xd0\x56"
    data = b"\xff\xd8" + scan + b"\xff\xd9"

    assert photo_file.jpeg_without_location(data) == data


def test_one_file_or_none_comes_back_as_a_list():
    field = MultipleFileField(required=False)
    file = SimpleUploadedFile("a.jpg", b"x")

    assert (field.clean(file), field.clean(None)) == ([file], [])


def test_the_phone_box_is_a_field_like_any_other(member_client):
    page = member_client.get(reverse("photos:upload")).text

    assert re.search(
        r'<div class="field">\s*<label class="field__check">'
        r'<input type="checkbox" name="phone"[^>]*> Nufotografuota telefonu</label>\s*'
        r"</div>",
        page,
    )
