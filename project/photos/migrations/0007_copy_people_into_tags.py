from django.db import migrations


def people_into_tags(apps, schema_editor):
    Photo = apps.get_model("photos", "Photo")
    Tag = apps.get_model("photos", "Tag")
    rows = Photo.people.through.objects.values_list("photo_id", "person_id")
    Tag.objects.bulk_create(
        Tag(photo_id=photo, person_id=person) for photo, person in rows
    )


def tags_into_people(apps, schema_editor):
    Photo = apps.get_model("photos", "Photo")
    Tag = apps.get_model("photos", "Tag")
    through = Photo.people.through
    rows = Tag.objects.values_list("photo_id", "person_id")
    through.objects.bulk_create(
        through(photo_id=photo, person_id=person) for photo, person in rows
    )


class Migration(migrations.Migration):
    dependencies = [
        ("photos", "0006_tag"),
    ]

    operations = [
        migrations.RunPython(people_into_tags, tags_into_people),
    ]
