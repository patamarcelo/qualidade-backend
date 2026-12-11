from django.db import migrations, models
import re
import unicodedata


# Snapshot of the former balanca-ubs routing dictionaries.
DESTINATIONS = {
    "bencao de deus": ("0206", "01"),
    "cacique": ("0208", "01"),
    "campo guapo": ("0208", "01"),
    "safira": ("0208", "01"),
    "capivara": ("0202", "01"),
    "cervo": ("0202", "01"),
    "jacare": ("0202", "01"),
    "tucano": ("0202", "01"),
    "tuiuiu": ("0202", "01"),
    "eldorado": ("0207", "17"),
    "lago verde": ("0207", "14"),
    "santa maria": ("0207", "19"),
    "fazendinha": ("0207", "01"),
    "ouro verde": ("0207", "01"),
    "ouro branco": ("0206", "06"),
}


def normalize(value):
    value = "".join(c for c in unicodedata.normalize("NFKD", value) if not unicodedata.combining(c))
    return re.sub(r"^(fazenda|projeto)\s+", "", " ".join(value.lower().split()))


def seed_pre_st(apps, schema_editor):
    Projeto = apps.get_model("diamante", "Projeto")
    db = schema_editor.connection.alias
    for project in Projeto.objects.using(db).all().iterator():
        destination = DESTINATIONS.get(normalize(project.nome))
        if destination:
            Projeto.objects.using(db).filter(pk=project.pk).update(
                protheus_enabled=True,
                protheus_filial=destination[0],
                protheus_armazem=destination[1],
            )


class Migration(migrations.Migration):
    dependencies = [("diamante", "0156_farm_warehouse_projects")]
    operations = [
        migrations.AddField(model_name="projeto", name="protheus_enabled", field=models.BooleanField("Habilitar abertura de Pré-ST", default=False)),
        migrations.AddField(model_name="projeto", name="protheus_filial", field=models.CharField("Filial Protheus (Pré-ST)", max_length=4, blank=True, default="")),
        migrations.AddField(model_name="projeto", name="protheus_armazem", field=models.CharField("Armazém Protheus (Pré-ST)", max_length=2, blank=True, default="")),
        migrations.RunPython(seed_pre_st, migrations.RunPython.noop),
    ]
