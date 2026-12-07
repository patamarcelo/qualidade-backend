from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("diamante", "0147_agrofitproduto")]
    operations = [
        migrations.AddField(model_name="projeto", name="farmbox_enabled", field=models.BooleanField("Aplicações gerenciadas pelo Farmbox", default=True)),
        migrations.AddField(model_name="projeto", name="farm_applicacoes_enabled", field=models.BooleanField("Aplicações gerenciadas pelo FarmApplicacoes", default=False)),
        migrations.AddField(model_name="appfarmboxintegration", name="provider", field=models.CharField("Sistema de aplicações", max_length=20, choices=[("farmbox", "Farmbox"), ("farmapplicacoes", "FarmApplicacoes")], default="farmbox", db_index=True)),
    ]
