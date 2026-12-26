from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("wote", "0007_youtube_video_vote")]

    operations = [
        migrations.CreateModel(
            name="LiveVoteRecordingConsent",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("telegram_id", models.PositiveBigIntegerField(unique=True)),
                ("consent", models.BooleanField(default=False)),
            ],
        ),
        migrations.AddField(
            model_name="livevote",
            name="recording_display_approved",
            field=models.BooleanField(default=False),
        ),
    ]
