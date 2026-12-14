from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [("diamante", "0156_farm_warehouse_projects")]
    operations = [
        migrations.AddField(model_name="farmstockmovement", name="unit_cost", field=models.DecimalField(max_digits=18, decimal_places=6, null=True, blank=True)),
        migrations.AddField(model_name="farmstockmovement", name="total_cost", field=models.DecimalField(max_digits=24, decimal_places=6, null=True, blank=True)),
        migrations.AddField(model_name="farmstockbalance", name="average_unit_cost", field=models.DecimalField(max_digits=18, decimal_places=6, null=True, blank=True)),
        migrations.AddField(model_name="farmstockbalance", name="inventory_value", field=models.DecimalField(max_digits=24, decimal_places=6, null=True, blank=True)),
        migrations.CreateModel(name="FarmStockReceipt", fields=[
            ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
            ("document", models.CharField(max_length=80)),
            ("series", models.CharField(max_length=20)),
            ("origin_branch", models.CharField(max_length=40)),
            ("destination_branch", models.CharField(max_length=20)),
            ("destination_storage", models.CharField(max_length=20)),
            ("status", models.CharField(max_length=24, default="unassigned", db_index=True)),
            ("destination_audit", models.JSONField(default=list, blank=True)),
            ("created_at", models.DateTimeField(auto_now_add=True)),
            ("event", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="stock_receipts", to="diamante.protheusintegrationevent")),
            ("warehouse", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, null=True, blank=True, to="diamante.farmwarehouse")),
        ]),
        migrations.CreateModel(name="FarmStockReceiptItem", fields=[
            ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
            ("item_index", models.PositiveIntegerField()),
            ("protheus_code", models.CharField(max_length=80)),
            ("description", models.CharField(max_length=300)),
            ("fiscal_quantity", models.DecimalField(max_digits=18, decimal_places=6)),
            ("fiscal_value", models.DecimalField(max_digits=24, decimal_places=6, null=True, blank=True)),
            ("expected_quantity", models.DecimalField(max_digits=18, decimal_places=6, null=True, blank=True)),
            ("unit", models.CharField(max_length=8, blank=True, default="")),
            ("source", models.JSONField(default=dict)),
            ("received_quantity", models.DecimalField(max_digits=18, decimal_places=6, null=True, blank=True)),
            ("confirmed_by", models.CharField(max_length=128, blank=True, default="")),
            ("confirmed_at", models.DateTimeField(null=True, blank=True)),
            ("note", models.CharField(max_length=2000, blank=True, default="")),
            ("receipt", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="items", to="diamante.farmstockreceipt")),
            ("product", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, null=True, blank=True, to="diamante.defensivo")),
            ("movement", models.OneToOneField(on_delete=django.db.models.deletion.PROTECT, null=True, blank=True, related_name="fiscal_receipt_item", to="diamante.farmstockmovement")),
        ]),
        migrations.AddConstraint(model_name="farmstockreceipt", constraint=models.UniqueConstraint(fields=["document", "series", "origin_branch", "destination_branch", "destination_storage"], name="farm_receipt_fiscal_key")),
        migrations.AddConstraint(model_name="farmstockreceiptitem", constraint=models.UniqueConstraint(fields=["receipt", "item_index"], name="farm_receipt_item_index")),
    ]
