from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [("roadmaps", "0015_topiclessoncache"), migrations.swappable_dependency(settings.AUTH_USER_MODEL)]
    operations = [
        migrations.CreateModel(
            name="UserVideoChoice",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("target_type", models.CharField(choices=[("module", "Module"), ("topic", "Topic")], max_length=10)),
                ("target_id", models.CharField(max_length=80)),
                ("video_id", models.CharField(max_length=80)),
                ("chosen_at", models.DateTimeField(auto_now=True)),
                ("changed_count", models.IntegerField(default=0)),
                ("roadmap", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="video_choices", to="roadmaps.roadmap")),
                ("user", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="video_choices", to=settings.AUTH_USER_MODEL)),
            ],
            options={"unique_together": {("user", "roadmap", "target_type", "target_id")}},
        ),
    ]
