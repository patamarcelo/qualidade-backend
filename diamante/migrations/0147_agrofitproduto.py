from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("diamante", "0146_planner_divisoes")]

    operations = [
        migrations.CreateModel(
            name="AgrofitProduto",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("registro_mapa", models.CharField(max_length=40, unique=True, verbose_name="Registro MAPA")),
                ("marcas_comerciais", models.JSONField(default=list, verbose_name="Marcas comerciais")),
                ("busca_normalizada", models.TextField(blank=True, verbose_name="Busca normalizada")),
                ("dados_completos", models.JSONField(default=dict, verbose_name="Resposta integral Agrofit")),
                ("ativo", models.BooleanField(db_index=True, default=True, verbose_name="Presente no catálogo")),
                ("sincronizado_em", models.DateTimeField(verbose_name="Última sincronização")),
            ],
            options={
                "verbose_name": "Produto Agrofit",
                "verbose_name_plural": "Catálogo Agrofit",
                "ordering": ["registro_mapa"],
            },
        ),
    ]
