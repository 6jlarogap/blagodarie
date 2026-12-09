import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("wote", "0005_live_vote")]

    operations = [
        migrations.AlterField(
            model_name="livevoteevent",
            name="host_telegram_id",
            field=models.PositiveBigIntegerField(null=True),
        ),
        migrations.AddField(
            model_name="livevoteevent",
            name="telegram_chat_id",
            field=models.BigIntegerField(null=True),
        ),
        migrations.AddField(
            model_name="livevoteevent",
            name="scheduled_at",
            field=models.DateTimeField(null=True),
        ),
        migrations.AddField(
            model_name="livevoteevent",
            name="post_message_id",
            field=models.PositiveBigIntegerField(null=True),
        ),
        migrations.AddField(
            model_name="livevoteevent",
            name="post_claim_token",
            field=models.UUIDField(null=True),
        ),
        migrations.AddField(
            model_name="livevoteevent",
            name="post_claim_until",
            field=models.DateTimeField(null=True),
        ),
        migrations.CreateModel(
            name="TelegramVideoChat",
            fields=[
                ("chat_id", models.BigIntegerField(primary_key=True, serialize=False)),
                ("message_id", models.PositiveBigIntegerField(default=0)),
                ("event", models.ForeignKey(
                    null=True, on_delete=django.db.models.deletion.SET_NULL, to="wote.livevoteevent",
                )),
            ],
        ),
        migrations.CreateModel(
            name="TelegramVideoChatMessage",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("message_id", models.PositiveBigIntegerField()),
                ("kind", models.CharField(max_length=9)),
                ("message_date", models.DateTimeField()),
                ("chat", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to="wote.telegramvideochat")),
                ("event", models.ForeignKey(
                    null=True, on_delete=django.db.models.deletion.SET_NULL, to="wote.livevoteevent",
                )),
            ],
            options={
                "constraints": [
                    models.UniqueConstraint(fields=("chat", "message_id"), name="wote_video_chat_message_unique"),
                ],
            },
        ),
    ]
