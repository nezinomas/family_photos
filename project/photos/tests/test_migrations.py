from datetime import datetime, timezone

import pytest
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.db.migrations.recorder import MigrationRecorder

pytestmark = pytest.mark.django_db(transaction=True)

BEFORE = [("photos", "0003_hidden_at_shown_at"), ("users", "0004_loginlink")]
AFTER = [("photos", "0009_names_unique_in_the_column")]
BEFORE_PRECISION = AFTER
AFTER_PRECISION = [("photos", "0010_year_precision")]


def migrate(targets):
    executor = MigrationExecutor(connection)
    executor.migrate(targets)
    return executor.loader.project_state(targets).apps


@pytest.fixture()
def rolled_back(settings):
    """Rolls the schema back with real migrations (the suite runs without them)."""
    settings.MIGRATION_MODULES = {}
    recorder = MigrationRecorder(connection)
    leaves = MigrationExecutor(connection).loader.graph.leaf_nodes()
    # the test database was built from the models: every migration is in it
    for app, name in MigrationExecutor(connection).loader.graph.nodes:
        recorder.record_applied(app, name)
    try:
        yield migrate
    finally:
        migrate(leaves)
        recorder.flush()


@pytest.fixture()
def old_apps(rolled_back):
    """The schema before Stage 8."""
    return rolled_back(BEFORE)


def make_photo(apps, number, **fields):
    batch, _ = apps.get_model("photos", "Batch").objects.get_or_create(
        number=1,
        defaults={
            "with_backs": True,
            "scanned_at": datetime(2026, 12, 1, tzinfo=timezone.utc),
        },
    )
    return apps.get_model("photos", "Photo").objects.create(
        number=number, batch=batch, status="ok", **fields
    )


def test_every_tag_survives_the_move_to_tags(old_apps):
    Person = old_apps.get_model("photos", "Person")
    ona, jonas = Person.objects.create(name="Ona"), Person.objects.create(name="Jonas")
    make_photo(old_apps, 1).people.add(ona, jonas)
    make_photo(old_apps, 2).people.add(ona)

    apps = migrate(AFTER)

    tags = apps.get_model("photos", "Tag").objects.values_list(
        "photo__number", "person__name", "position_note"
    )
    assert sorted(tags) == [(1, "Jonas", ""), (1, "Ona", ""), (2, "Ona", "")]


def test_the_writing_on_the_back_moves_into_notes(old_apps):
    make_photo(old_apps, 1, notes="Kraštas nukirptas", transcription="Mielai Onutei")
    make_photo(old_apps, 2, transcription="Kaunas, 1956")
    make_photo(old_apps, 3, notes="Kraštas nukirptas")

    apps = migrate(AFTER)

    notes = apps.get_model("photos", "Photo").objects.order_by("number")
    assert [p.notes for p in notes] == [
        "Kraštas nukirptas\n\nUžrašas:\nMielai Onutei",
        "Užrašas:\nKaunas, 1956",
        "Kraštas nukirptas",
    ]


def test_each_approximate_year_becomes_about(rolled_back):
    old = rolled_back(BEFORE_PRECISION)
    make_photo(old, 1, year=1955, year_approximate=True)
    make_photo(old, 2, year=1955, year_approximate=False)
    # a year in the writing is never the photo's date
    make_photo(old, 3, year=None, notes="Užrašas: Kaunas, 1955 m.")
    make_photo(old, 4, year=None, year_approximate=True)

    apps = migrate(AFTER_PRECISION)

    photos = apps.get_model("photos", "Photo").objects.order_by("number")
    assert list(photos.values_list("number", "year", "year_precision")) == [
        (1, 1955, "about"),
        (2, 1955, "exact"),
        (3, None, "exact"),
        (4, None, "exact"),
    ]
