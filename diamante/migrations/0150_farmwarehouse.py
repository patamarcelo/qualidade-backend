from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [("diamante", "0149_farmapplicacoessequence")]
    operations = [
        migrations.CreateModel(
            name="FarmWarehouse",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("name", models.CharField(max_length=120)),
                ("active", models.BooleanField(default=True)),
                ("is_default", models.BooleanField(default=False)),
                ("filial", models.CharField(max_length=20, blank=True, default="")),
                ("armazem", models.CharField(max_length=20, blank=True, default="")),
                ("projeto", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="farm_warehouses", to="diamante.projeto")),
            ],
            options={"ordering": ["name"]},
        ),
        migrations.AddConstraint(model_name="farmwarehouse", constraint=models.UniqueConstraint(fields=("projeto", "name"), name="farm_wh_project_name")),
        migrations.AddConstraint(model_name="farmwarehouse", constraint=models.UniqueConstraint(fields=("projeto",), condition=models.Q(is_default=True), name="farm_wh_one_default")),
        migrations.AddConstraint(model_name="farmwarehouse", constraint=models.CheckConstraint(check=models.Q(is_default=False) | models.Q(active=True), name="farm_wh_default_active")),
    ]
