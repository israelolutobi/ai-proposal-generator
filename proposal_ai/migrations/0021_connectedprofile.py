from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion

class Migration(migrations.Migration):
    dependencies = [
        ("proposal_ai", "0020_billingaccount_stripe_mode_alter_billingaccount_user_and_more"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]
    operations = [
        migrations.CreateModel(
            name="ConnectedProfile",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("provider", models.CharField(max_length=20, choices=[
                    ("github", "GitHub"), ("linkedin", "LinkedIn"), ("upwork", "Upwork")])),
                ("provider_user_id", models.CharField(max_length=255)),
                ("display_name", models.CharField(max_length=255)),
                ("facts", models.JSONField(default=list)),
                ("selected_ids", models.JSONField(default=list)),
                ("include_in_proposals", models.BooleanField(default=False)),
                ("imported_at", models.DateTimeField(auto_now=True)),
                ("user", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE,
                    related_name="connected_profiles", to=settings.AUTH_USER_MODEL)),
            ],
            options={"constraints": [
                models.UniqueConstraint(fields=["user", "provider"],
                                        name="pq_connected_profile_user_provider")
            ]},
        ),
    ]
