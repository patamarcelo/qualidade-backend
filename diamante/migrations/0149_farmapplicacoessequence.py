from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [("diamante", "0148_farm_applicacoes_providers")]
    operations = [
        migrations.CreateModel(
            name="FarmApplicacoesSequence",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("last_number", models.PositiveBigIntegerField(default=0)),
                ("projeto", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to="diamante.projeto")),
                ("safra", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to="diamante.safra")),
            ],
            options={"verbose_name": "Sequência FarmApplicacoes", "verbose_name_plural": "Sequências FarmApplicacoes",
                     "constraints": [models.UniqueConstraint(fields=("projeto", "safra"), name="farmapp_sequence_project_season")]},
        ),
    ]
