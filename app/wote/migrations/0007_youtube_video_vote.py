from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("wote", "0006_telegram_video_chat")]

    operations = [
        migrations.AddField(
            model_name="livevoteevent",
            name="youtube_id",
            field=models.CharField(blank=True, default="", max_length=11),
        ),
        migrations.AddField(
            model_name="livevoteevent",
            name="youtube_live",
            field=models.BooleanField(default=False),
        ),
        migrations.AddField(
            model_name="livevote",
            name="position_seconds",
            field=models.PositiveIntegerField(null=True),
        ),
    ]
