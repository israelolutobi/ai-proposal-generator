from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("proposal_ai", "0022_proposal_generation_explanation"),
    ]

    operations = [
        migrations.AlterField(
            model_name="connectedprofile",
            name="provider",
            field=models.CharField(
                max_length=20,
                choices=[
                    ("github", "GitHub"),
                    ("linkedin", "LinkedIn"),
                    ("linkedin_export", "LinkedIn CSV export (user-uploaded)"),
                    ("cv_import", "CV excerpts (user-uploaded)"),
                    ("upwork", "Upwork"),
                ],
            ),
        ),
    ]
