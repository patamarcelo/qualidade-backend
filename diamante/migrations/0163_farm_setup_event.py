from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("diamante", "0162_farm_requisitions_transfers")]
    operations = [
        migrations.CreateModel(
            name="FarmSetupEvent",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("actor_uid", models.CharField(max_length=128)),
                ("actor_email", models.EmailField(blank=True, default="", max_length=254)),
                ("operation", models.CharField(max_length=32)),
                ("summary", models.JSONField(default=dict)),
                ("created_at", models.DateTimeField(auto_now_add=True, db_index=True)),
            ],
            options={"ordering": ["-created_at", "-pk"]},
        ),
    ]
