from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [("diamante", "0144_talhao_geometria_base")]
    operations = [
        migrations.AddField(
            model_name="talhao", name="talhao_origem",
            field=models.ForeignKey(null=True, blank=True, on_delete=django.db.models.deletion.PROTECT,
                                    related_name="subtalhoes", to="diamante.talhao"),
        ),
        migrations.AddField(
            model_name="plantio", name="farmbox_update_geometry",
            field=models.BooleanField(default=True, verbose_name="Atualizar geometria via Farmbox"),
        ),
    ]
