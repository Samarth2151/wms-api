"""Create the fixed 5x5 floor plan used by warehouse operations."""

from django.db import migrations


def create_floor_locations(apps, schema_editor):
    StorageLocation = apps.get_model("warehouse", "StorageLocation")
    database = schema_editor.connection.alias
    locations = []

    for row in range(1, 6):
        for column in "ABCDE":
            code = f"{column}{row}"
            locations.append(
                StorageLocation(
                    code=code,
                    column=column,
                    row=row,
                    location_type="TRANSFER" if code == "A1" else "STORAGE",
                )
            )

    StorageLocation.objects.using(database).bulk_create(locations)


def remove_floor_locations(apps, schema_editor):
    StorageLocation = apps.get_model("warehouse", "StorageLocation")
    database = schema_editor.connection.alias
    codes = [f"{column}{row}" for row in range(1, 6) for column in "ABCDE"]
    StorageLocation.objects.using(database).filter(code__in=codes).delete()


class Migration(migrations.Migration):
    dependencies = [
        ("warehouse", "0001_initial"),
    ]

    operations = [
        migrations.RunPython(create_floor_locations, remove_floor_locations),
    ]
