from django.db import migrations, models


def approximate_into_precision(apps, schema_editor):
    # the import marked "about", decades and spans alike as approximate; all
    # become "about" (the year column is never re-read from the notes)
    Photo = apps.get_model("photos", "Photo")
    # an undated photo stays exact, as the edit form keeps it
    dated = Photo.objects.filter(year_approximate=True, year__isnull=False)
    dated.update(year_precision="about")


def precision_into_approximate(apps, schema_editor):
    Photo = apps.get_model("photos", "Photo")
    Photo.objects.exclude(year_precision="exact").update(year_approximate=True)


class Migration(migrations.Migration):
    dependencies = [
        ("photos", "0009_names_unique_in_the_column"),
    ]

    operations = [
        migrations.AddField(
            model_name="photo",
            name="year_precision",
            field=models.CharField(
                choices=[
                    ("exact", "Exact year"),
                    ("about", "About that year"),
                    ("decade", "That decade"),
                ],
                default="exact",
                max_length=10,
                verbose_name="How sure",
            ),
        ),
        migrations.RunPython(approximate_into_precision, precision_into_approximate),
        migrations.RemoveField(
            model_name="photo",
            name="year_approximate",
        ),
    ]
