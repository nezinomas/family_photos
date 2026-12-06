from django.db import migrations, models


def blank_to_null(apps, schema_editor):
    # a unique column takes many NULLs but only one ""
    apps.get_model("users", "User").objects.filter(email="").update(email=None)


def null_to_blank(apps, schema_editor):
    apps.get_model("users", "User").objects.filter(email=None).update(email="")


class Migration(migrations.Migration):
    dependencies = [
        ("users", "0002_invite_revoked_at"),
    ]

    operations = [
        migrations.AlterField(
            model_name="user",
            name="email",
            field=models.EmailField(
                blank=True, max_length=254, null=True, verbose_name="Email (optional)"
            ),
        ),
        migrations.RunPython(blank_to_null, null_to_blank),
        migrations.AlterField(
            model_name="user",
            name="email",
            field=models.EmailField(
                blank=True,
                max_length=254,
                null=True,
                unique=True,
                verbose_name="Email (optional)",
            ),
        ),
    ]
