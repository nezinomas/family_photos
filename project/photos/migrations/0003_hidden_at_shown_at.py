from django.db import migrations, models
from django.db.models import OuterRef, Subquery
from django.utils import timezone


def split_hidden_from_published(apps, schema_editor):
    """A photo unpublished inside a published batch was withdrawn by hand: hidden."""
    Batch = apps.get_model("photos", "Batch")
    Photo = apps.get_model("photos", "Photo")
    imported_at = Batch.objects.filter(pk=OuterRef("batch_id")).values("imported_at")
    Photo.objects.filter(published=True).update(shown_at=Subquery(imported_at))
    # ids first: MariaDB before 10.3.2 refuses an UPDATE reading its own table
    released = set(
        Photo.objects.filter(published=True).values_list("batch_id", flat=True)
    )
    Photo.objects.filter(published=False, batch_id__in=released).update(
        published=True, hidden_at=timezone.now()
    )


def join_hidden_into_published(apps, schema_editor):
    Photo = apps.get_model("photos", "Photo")
    Photo.objects.filter(hidden_at__isnull=False).update(published=False)


class Migration(migrations.Migration):
    dependencies = [
        ("photos", "0002_initial"),
    ]

    operations = [
        migrations.AddField(
            model_name="photo",
            name="hidden_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="photo",
            name="shown_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.RunPython(split_hidden_from_published, join_hidden_into_published),
    ]
