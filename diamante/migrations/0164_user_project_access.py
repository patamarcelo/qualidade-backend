from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("diamante", "0163_farm_setup_event")]
    operations = [
        migrations.CreateModel(
            name="UserProjectAccess",
            fields=[
                ("uid", models.CharField(max_length=128, primary_key=True, serialize=False)),
                ("project_ids", models.JSONField(default=list)),
                ("legacy_names", models.JSONField(default=list)),
                ("updated_by", models.CharField(max_length=128)),
                ("updated_at", models.DateTimeField(auto_now=True)),
            ],
        ),
    ]
