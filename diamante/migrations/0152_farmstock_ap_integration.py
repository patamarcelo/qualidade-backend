from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [("diamante", "0151_farmstock")]
    operations = [
        migrations.AddField(model_name="farmwarehouse", name="stock_enabled_at", field=models.DateTimeField(null=True, blank=True)),
        migrations.AddField(model_name="farmstockmovement", name="application_id", field=models.BigIntegerField(null=True, blank=True)),
        migrations.AddField(model_name="farmstockmovement", name="application_code", field=models.CharField(max_length=80, blank=True, default="")),
        migrations.AddField(model_name="farmstockmovement", name="ap_movement_id", field=models.BigIntegerField(null=True, blank=True, db_index=True)),
        migrations.AlterField(model_name="farmstockmovement", name="kind", field=models.CharField(max_length=24, choices=[("opening", "Saldo inicial"), ("entry", "Entrada"), ("exit", "Saída"), ("adjustment_in", "Ajuste positivo"), ("adjustment_out", "Ajuste negativo"), ("ap_exit", "Retirada AP"), ("ap_return", "Devolução AP"), ("ap_reverse_in", "Estorno de retirada AP"), ("ap_reverse_out", "Estorno de devolução AP")])),
        migrations.CreateModel(name="FarmStockPending", fields=[
            ("operation_id", models.UUIDField(primary_key=True, serialize=False)),
            ("warehouse", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to="diamante.farmwarehouse")),
            ("application_id", models.BigIntegerField()),
            ("application_code", models.CharField(max_length=80)),
            ("actor_uid", models.CharField(max_length=128)),
            ("expected_version", models.CharField(max_length=80)),
            ("entries", models.JSONField(default=list)),
            ("payload", models.JSONField(default=dict)),
            ("state", models.CharField(max_length=16, default="pending", db_index=True)),
            ("created_at", models.DateTimeField(auto_now_add=True)),
        ]),
        migrations.AddConstraint(model_name="farmstockpending", constraint=models.UniqueConstraint(fields=("warehouse",), condition=models.Q(state="pending"), name="farm_stock_one_pending_wh")),
    ]
