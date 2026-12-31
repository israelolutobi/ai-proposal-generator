from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("proposal_ai", "0021_connectedprofile"),
    ]

    operations = [
        migrations.AddField(
            model_name="proposal",
            name="generation_explanation",
            field=models.JSONField(blank=True, default=dict),
        ),
    ]
