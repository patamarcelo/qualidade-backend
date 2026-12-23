from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [("diamante", "0161_farmwarehouse_mandatory_stock")]
    operations = [
        migrations.AddField(model_name="farmstockreceipt", name="source_type", field=models.CharField(max_length=16, choices=[("fiscal", "Nota Fiscal"), ("requisition", "Requisição")], default="fiscal", db_index=True)),
        migrations.AddField(model_name="farmstockreceipt", name="request_id", field=models.UUIDField(null=True, blank=True, unique=True)),
        migrations.AddField(model_name="farmstockreceipt", name="created_by", field=models.CharField(max_length=128, blank=True, default="")),
        migrations.AddField(model_name="farmstockreceipt", name="request_note", field=models.CharField(max_length=1000, blank=True, default="")),
        migrations.AlterField(model_name="farmstockreceipt", name="event", field=models.ForeignKey(to="diamante.protheusintegrationevent", on_delete=django.db.models.deletion.PROTECT, related_name="stock_receipts", null=True, blank=True)),
        migrations.AlterField(model_name="farmstockreceiptitem", name="fiscal_quantity", field=models.DecimalField(max_digits=18, decimal_places=6, null=True, blank=True)),
        migrations.AddField(model_name="farmstockreceiptitem", name="requested_quantity", field=models.DecimalField(max_digits=18, decimal_places=6, null=True, blank=True)),
        migrations.AddField(model_name="farmstockmovement", name="transfer_id", field=models.UUIDField(null=True, blank=True, db_index=True)),
        migrations.AlterField(model_name="farmstockmovement", name="kind", field=models.CharField(max_length=24, choices=[("opening", "Saldo inicial"), ("entry", "Entrada"), ("exit", "Saída"), ("adjustment_in", "Ajuste positivo"), ("adjustment_out", "Ajuste negativo"), ("ap_exit", "Retirada AP"), ("ap_return", "Devolução AP"), ("ap_reverse_in", "Estorno de retirada AP"), ("ap_reverse_out", "Estorno de devolução AP"), ("manual_reverse_in", "Estorno de saída"), ("manual_reverse_out", "Estorno de entrada"), ("transfer_out", "Saída por transferência"), ("transfer_in", "Entrada por transferência")])),
        migrations.AddConstraint(model_name="farmstockmovement", constraint=models.UniqueConstraint(fields=["transfer_id", "kind"], condition=models.Q(transfer_id__isnull=False), name="farm_stock_transfer_side")),
        migrations.AddConstraint(model_name="farmstockmovement", constraint=models.CheckConstraint(check=(models.Q(kind__in=["transfer_in","transfer_out"], transfer_id__isnull=False) | (~models.Q(kind__in=["transfer_in","transfer_out"]) & models.Q(transfer_id__isnull=True))), name="farm_stock_transfer_ref")),
        migrations.AddConstraint(model_name="farmstockreceipt", constraint=models.CheckConstraint(check=(models.Q(source_type="fiscal", event__isnull=False, request_id__isnull=True) | models.Q(source_type="requisition", event__isnull=True, request_id__isnull=False)), name="farm_receipt_source_ref")),
        migrations.AddConstraint(model_name="farmstockreceiptitem", constraint=models.CheckConstraint(check=(models.Q(fiscal_quantity__isnull=False, requested_quantity__isnull=True) | models.Q(fiscal_quantity__isnull=True, requested_quantity__gt=0, requested_quantity__isnull=False)), name="farm_receipt_item_source_qty")),
    ]
