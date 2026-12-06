from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("photos", "0004_transcription_into_notes"),
    ]

    operations = [
        migrations.AddField(
            model_name="photo",
            name="description",
            field=models.TextField(
                blank=True, max_length=4000, verbose_name="Description"
            ),
        ),
    ]
