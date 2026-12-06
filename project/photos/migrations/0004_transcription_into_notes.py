from django.db import migrations

# the year parser (Stage 9) reads notes only above this line: a year in the
# handwriting is never the photo's date
MARK = "Užrašas:\n"


def move_into_notes(apps, schema_editor):
    Photo = apps.get_model("photos", "Photo")
    for photo in Photo.objects.exclude(transcription=""):
        head = f"{photo.notes}\n\n" if photo.notes else ""
        photo.notes = f"{head}{MARK}{photo.transcription}"
        photo.save(update_fields=["notes"])


def move_back(apps, schema_editor):
    Photo = apps.get_model("photos", "Photo")
    for photo in Photo.objects.filter(notes__contains=MARK):
        head, _, writing = photo.notes.rpartition(MARK)
        photo.notes = head.removesuffix("\n\n")
        photo.transcription = writing
        photo.save(update_fields=["notes", "transcription"])


class Migration(migrations.Migration):
    dependencies = [
        ("photos", "0003_hidden_at_shown_at"),
    ]

    operations = [
        migrations.RunPython(move_into_notes, move_back),
        migrations.RemoveField(model_name="photo", name="transcription"),
    ]
