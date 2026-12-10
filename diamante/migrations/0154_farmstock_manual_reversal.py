from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [("diamante", "0153_farmstock_allow_negative")]
    operations = [
        migrations.AddField(model_name="farmstockmovement", name="reverses", field=models.OneToOneField(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="reversal", to="diamante.farmstockmovement")),
        migrations.AlterField(model_name="farmstockmovement", name="kind", field=models.CharField(max_length=24, choices=[("opening", "Saldo inicial"), ("entry", "Entrada"), ("exit", "Saída"), ("adjustment_in", "Ajuste positivo"), ("adjustment_out", "Ajuste negativo"), ("ap_exit", "Retirada AP"), ("ap_return", "Devolução AP"), ("ap_reverse_in", "Estorno de retirada AP"), ("ap_reverse_out", "Estorno de devolução AP"), ("manual_reverse_in", "Estorno de saída"), ("manual_reverse_out", "Estorno de entrada")])),
    ]
