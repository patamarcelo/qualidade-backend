from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("diamante", "0152_farmstock_ap_integration")]
    operations = [
        migrations.RemoveConstraint(model_name="farmstockbalance", name="farm_stock_nonnegative"),
        migrations.RemoveConstraint(model_name="farmstockmovement", name="farm_stock_move_nonnegative"),
    ]
