from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("photos", "0007_copy_people_into_tags"),
    ]

    # the old table goes; the field comes back reading the tags, so its readers
    # (photo.people, the gallery's person filter) stay as they are
    operations = [
        migrations.RemoveField(model_name="photo", name="people"),
        migrations.AddField(
            model_name="photo",
            name="people",
            field=models.ManyToManyField(
                blank=True,
                related_name="photos",
                through="photos.Tag",
                to="photos.person",
            ),
        ),
    ]
