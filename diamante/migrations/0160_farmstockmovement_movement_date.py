from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("diamante", "0159_guarded_farmapp_sequence_project_deletion")]

    operations = [
        migrations.AddField(
            model_name="farmstockmovement",
            name="movement_date",
            field=models.DateField(blank=True, null=True),
        ),
    ]
