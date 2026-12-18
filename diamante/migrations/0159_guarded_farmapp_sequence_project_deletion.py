# Generated for guarded deletion of FarmApplicacoes project counters.
from django.db import migrations, models
import diamante.farm_applicacoes.project_deletion


class Migration(migrations.Migration):
    dependencies = [
        ("diamante", "0158_farm_stock_receipts"),
    ]

    operations = [
        migrations.AlterField(
            model_name="farmapplicacoessequence",
            name="projeto",
            field=models.ForeignKey(
                on_delete=diamante.farm_applicacoes.project_deletion.delete_project_sequence,
                to="diamante.projeto",
            ),
        ),
    ]
