import pytest
from django.core.exceptions import ImproperlyConfigured

from ..options import OPTIONS, as_settings, read_options


def test_a_key_left_out_takes_its_default():
    assert read_options({})["photo_max_mb"] == 7


def test_a_given_key_wins():
    assert read_options({"photo_max_mb": 12})["photo_max_mb"] == 12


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


def test_the_settings_carry_bytes_for_checks_and_mb_for_messages():
    values = as_settings(read_options({"photo_max_mb": 3}))

    assert (values["PHOTO_MAX_MB"], values["PHOTO_MAX_BYTES"]) == (3, 3 * 1024 * 1024)
