import uuid

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("wote", "0004_alter_video_source")]

    operations = [
        migrations.CreateModel(
            name="LiveVoteEvent",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("public_id", models.UUIDField(default=uuid.uuid4, editable=False, unique=True)),
                ("host_telegram_id", models.PositiveBigIntegerField()),
                ("starts_at", models.DateTimeField(null=True)),
                ("ends_at", models.DateTimeField(null=True)),
                ("revision", models.PositiveBigIntegerField(default=0)),
                ("changed_second", models.PositiveIntegerField(null=True)),
                ("recording_offset_seconds", models.FloatField(null=True)),
                ("transcript", models.JSONField(default=list)),
            ],
        ),
        migrations.CreateModel(
            name="LiveVote",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("telegram_id", models.PositiveBigIntegerField()),
                ("second", models.PositiveIntegerField()),
                ("choice", models.CharField(choices=[("yes", "Yes"), ("no", "No"), ("unclear", "Unclear")], max_length=7)),
                ("event", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to="wote.livevoteevent")),
            ],
            options={
                "constraints": [
                    models.UniqueConstraint(fields=("event", "second", "telegram_id"), name="wote_live_one_vote_per_second")
                ]
            },
        ),
    ]
