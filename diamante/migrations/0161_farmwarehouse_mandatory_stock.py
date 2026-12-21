from django.db import migrations, models
from django.utils import timezone


def activate_existing_warehouses(apps, schema_editor):
    # The cutover is a boundary for AP history, not a retroactive stock posting.
    Warehouse = apps.get_model("diamante", "FarmWarehouse")
    inactive_control = Warehouse.objects.using(schema_editor.connection.alias).filter(
        stock_enabled_at__isnull=True
    )
    # Wait for any in-flight AP movement to finish before setting the cutoff.
    list(inactive_control.select_for_update().order_by("pk").values_list("pk", flat=True))
    inactive_control.update(stock_enabled_at=timezone.now())


class Migration(migrations.Migration):
    dependencies = [("diamante", "0160_farmstockmovement_movement_date")]

    operations = [
        migrations.RunPython(activate_existing_warehouses, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="farmwarehouse",
            name="stock_enabled_at",
            field=models.DateTimeField(default=timezone.now),
        ),
    ]
