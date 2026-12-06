import pytest
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured

from ..options import OPTIONS, options_table, read_options


@pytest.mark.parametrize(
    ("given", "read"),
    [({}, 7), ({"photo_max_mb": 12}, 12)],
    ids=["left out takes its default", "given wins"],
)
def test_a_key(given, read):
    assert read_options(given)["photo_max_mb"] == read


def test_every_option_comes_back():
    assert set(read_options({})) == set(OPTIONS)


def test_an_unknown_key_stops_the_site():
    with pytest.raises(ImproperlyConfigured, match="photo_max_bm"):
        read_options({"photo_max_bm": 12})


@pytest.mark.parametrize("value", [0, 101, "7", 7.5, True])
def test_a_value_out_of_its_range_or_not_a_whole_number_stops_the_site(value):
    with pytest.raises(ImproperlyConfigured, match="photo_max_mb must be"):
        read_options({"photo_max_mb": value})


@pytest.mark.parametrize("key", list(OPTIONS))
def test_each_default_is_inside_its_range(key):
    option = OPTIONS[key]

    assert option.low <= option.default <= option.high


def test_the_suite_reads_the_defaults_in_bytes_for_checks_and_mb_for_messages():
    assert (settings.PHOTO_MAX_MB, settings.PHOTO_MAX_BYTES) == (7, 7 * 1024 * 1024)


CONF = {"options": {"photo_max_mb": 12}}


@pytest.mark.parametrize(
    "module", ["project.config.settings.production", "project.config.settings.develop"]
)
def test_the_site_reads_conf_options_whatever_else_the_shell_has_set(module):
    shell = {
        "DJANGO_SETTINGS_MODULE": module,
        "FAMILY_PHOTOS_DEFAULT_OPTIONS": "1",
    }

    assert options_table(CONF, shell) == {"photo_max_mb": 12}


def test_the_suite_reads_the_defaults_whatever_the_developers_conf_says():
    shell = {"DJANGO_SETTINGS_MODULE": "project.config.settings.testing"}

    assert options_table(CONF, shell) == {}
