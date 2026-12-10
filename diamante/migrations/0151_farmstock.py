from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [("diamante", "0150_farmwarehouse")]
    operations = [
        migrations.CreateModel(name="FarmStockBalance", fields=[
            ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
            ("unit", models.CharField(max_length=8)),
            ("quantity", models.DecimalField(max_digits=18, decimal_places=6, default=0)),
            ("updated_at", models.DateTimeField(auto_now=True)),
            ("warehouse", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to="diamante.farmwarehouse")),
            ("product", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to="diamante.defensivo")),
        ]),
        migrations.CreateModel(name="FarmStockMovement", fields=[
            ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
            ("unit", models.CharField(max_length=8)),
            ("kind", models.CharField(max_length=24, choices=[("opening", "Saldo inicial"), ("entry", "Entrada"), ("exit", "Saída"), ("adjustment_in", "Ajuste positivo"), ("adjustment_out", "Ajuste negativo")])),
            ("quantity", models.DecimalField(max_digits=18, decimal_places=6)),
            ("balance_after", models.DecimalField(max_digits=18, decimal_places=6)),
            ("operation_id", models.UUIDField(unique=True)),
            ("actor_uid", models.CharField(max_length=128)),
            ("note", models.CharField(max_length=2000)),
            ("created_at", models.DateTimeField(auto_now_add=True)),
            ("warehouse", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to="diamante.farmwarehouse")),
            ("product", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to="diamante.defensivo")),
        ], options={"ordering": ["-id"]}),
        migrations.AddConstraint(model_name="farmstockbalance", constraint=models.UniqueConstraint(fields=("warehouse", "product"), name="farm_stock_wh_product")),
        migrations.AddConstraint(model_name="farmstockbalance", constraint=models.CheckConstraint(check=models.Q(quantity__gte=0), name="farm_stock_nonnegative")),
        migrations.AddConstraint(model_name="farmstockmovement", constraint=models.CheckConstraint(check=models.Q(quantity__gt=0), name="farm_stock_move_positive")),
        migrations.AddConstraint(model_name="farmstockmovement", constraint=models.CheckConstraint(check=models.Q(balance_after__gte=0), name="farm_stock_move_nonnegative")),
        migrations.AddIndex(model_name="farmstockmovement", index=models.Index(fields=["warehouse", "product", "-id"], name="farm_stock_move_lookup")),
    ]
