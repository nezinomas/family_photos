"""What an administrator may change in `.conf`'s [options] table.

Each option is a whole number with a default and the range it must fall in; a key
left out takes its default, a key this file does not know or a value outside its
range stops the site at start, so a typo cannot pass unnoticed.
"""

from dataclasses import dataclass

from django.core.exceptions import ImproperlyConfigured


@dataclass(frozen=True)
class Option:
    default: int
    low: int
    high: int


OPTIONS = {
    # one photo a member uploads; nginx's client_max_body_size must let
    # upload_max_total_mb through
    "photo_max_mb": Option(7, 1, 100),
    "upload_max_files": Option(20, 1, 200),
    "upload_max_total_mb": Option(60, 1, 2000),
    # the scanner archive's zip on the review page (bigger ones: import_archive)
    "archive_max_mb": Option(2048, 1, 100_000),
    # past this a small file could unpack to gigabytes in memory
    "photo_max_megapixels": Option(52, 1, 500),
    # the copies made of every side; a change reaches photos imported or uploaded
    # after it
    "web_size_px": Option(1600, 200, 8000),
    "thumb_size_px": Option(480, 50, 2000),
    "web_quality": Option(85, 1, 95),
    "thumb_quality": Option(80, 1, 95),
    "heic_quality": Option(92, 1, 95),
    # fronts whose hashes differ in at most this many of 64 bits look alike; 8 was
    # chosen by a probe on the real archive (plan photos-v1, Stage 11 Log)
    "duplicate_threshold": Option(8, 0, 64),
    "invite_valid_days": Option(7, 1, 365),
    "login_link_valid_days": Option(7, 1, 365),
    "session_days": Option(90, 1, 3650),
    # the digest leaves out what was shown or said this close to its run
    "digest_settle_minutes": Option(5, 0, 1440),
    "gallery_page_size": Option(60, 1, 1000),
    # tiles loaded at once; the rest wait until scrolled near
    "gallery_eager_tiles": Option(12, 0, 1000),
    # people beside the prints before the rest fold
    "gallery_top_people": Option(12, 1, 1000),
    # with ?iki=N, at most this many pages come back together
    "gallery_max_pages": Option(10, 1, 100),
    "media_cache_hours": Option(24, 0, 8760),
}


def read_options(table: dict) -> dict[str, int]:
    """Every option: the table's value where given, else its default."""
    unknown = set(table) - set(OPTIONS)
    if unknown:
        raise ImproperlyConfigured(
            f".conf [options] has unknown keys: {', '.join(sorted(unknown))}"
        )
    values = {}
    for key, option in OPTIONS.items():
        value = table.get(key, option.default)
        # a bool is an int to Python, never a size or a count here
        if type(value) is not int or not option.low <= value <= option.high:
            raise ImproperlyConfigured(
                f".conf [options] {key} must be a whole number "
                f"from {option.low} to {option.high}"
            )
        values[key] = value
    return values
