from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("diamante", "0145_planner_geometry")]
    operations = [
        migrations.AddField(
            model_name="plantio", name="planner_divisoes",
            field=models.JSONField(default=list, blank=True, editable=False),
        ),
    ]
