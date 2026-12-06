from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("photos", "0008_people_through_tag"),
    ]

    # MariaDB never built the Lower(name) constraints; the column's
    # case-insensitive collation does their work
    operations = [
        migrations.RemoveConstraint(model_name="person", name="person_name_unique"),
        migrations.RemoveConstraint(model_name="place", name="place_name_unique"),
        migrations.AlterField(
            model_name="person",
            name="name",
            field=models.CharField(max_length=120, unique=True, verbose_name="Name"),
        ),
        migrations.AlterField(
            model_name="place",
            name="name",
            field=models.CharField(max_length=160, unique=True, verbose_name="Place"),
        ),
    ]
