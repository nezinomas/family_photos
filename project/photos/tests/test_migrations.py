from datetime import datetime, timezone

import pytest
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.db.migrations.recorder import MigrationRecorder

pytestmark = pytest.mark.django_db(transaction=True)

BEFORE = [("photos", "0003_hidden_at_shown_at"), ("users", "0004_loginlink")]
AFTER = [("photos", "0009_names_unique_in_the_column")]


def migrate(targets):
    executor = MigrationExecutor(connection)
    executor.migrate(targets)
    return executor.loader.project_state(targets).apps


@pytest.fixture()
def old_apps(settings):
    """The schema before Stage 8, with real migrations (the suite runs without)."""
    settings.MIGRATION_MODULES = {}
    recorder = MigrationRecorder(connection)
    leaves = MigrationExecutor(connection).loader.graph.leaf_nodes()
    # the test database was built from the models: every migration is in it
    for app, name in MigrationExecutor(connection).loader.graph.nodes:
        recorder.record_applied(app, name)
    try:
        yield migrate(BEFORE)
    finally:
        migrate(leaves)
        recorder.flush()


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
