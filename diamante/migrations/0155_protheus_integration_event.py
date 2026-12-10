from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("diamante", "0154_farmstock_manual_reversal")]
    operations = [
        migrations.CreateModel(
            name="ProtheusIntegrationEvent",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("event_type", models.CharField(max_length=20, choices=[("nf_received", "NF recebida"), ("nf_deleted", "Exclusão de NF")], db_index=True)),
                ("received_at", models.DateTimeField(auto_now_add=True, db_index=True)),
                ("completed_at", models.DateTimeField(null=True, blank=True)),
                ("document", models.CharField(max_length=80, blank=True, default="", db_index=True)),
                ("origin_branch", models.CharField(max_length=40, blank=True, default="", db_index=True)),
                ("content_type", models.CharField(max_length=200, blank=True, default="")),
                ("body_sha256", models.CharField(max_length=64, blank=True, default="", db_index=True)),
                ("raw_body", models.TextField(blank=True, default="")),
                ("payload", models.JSONField(default=dict, blank=True)),
                ("enriched_payload", models.JSONField(default=dict, blank=True)),
                ("result", models.JSONField(default=dict, blank=True)),
                ("status", models.CharField(max_length=20, default="received", choices=[("received", "Recebido"), ("parsed", "Interpretado"), ("completed", "Processado"), ("failed", "Falha no processamento")], db_index=True)),
            ],
            options={"ordering": ["-received_at", "-pk"], "verbose_name": "Evento fiscal Protheus", "verbose_name_plural": "Eventos fiscais Protheus"},
        ),
    ]
