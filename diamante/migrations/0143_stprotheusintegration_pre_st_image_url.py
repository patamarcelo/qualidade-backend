from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("diamante", "0142_fazenda_encarregado_farmbox_and_more"),
    ]

    operations = [
        migrations.AddField(
            model_name="stprotheusintegration",
            name="pre_st_image_url",
            field=models.URLField(
                "URL da imagem da Pré-ST", max_length=2048, blank=True, default=""
            ),
        ),
    ]
