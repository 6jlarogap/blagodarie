import uuid

from django.db import models


class LiveVoteRecordingConsent(models.Model):
    telegram_id = models.PositiveBigIntegerField(unique=True)
    consent = models.BooleanField(default=False)


class LiveVoteEvent(models.Model):
    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    host_telegram_id = models.PositiveBigIntegerField(null=True)
    telegram_chat_id = models.BigIntegerField(null=True)
    scheduled_at = models.DateTimeField(null=True)
    starts_at = models.DateTimeField(null=True)
    ends_at = models.DateTimeField(null=True)
    revision = models.PositiveBigIntegerField(default=0)
    changed_second = models.PositiveIntegerField(null=True)
    recording_offset_seconds = models.FloatField(null=True)
    transcript = models.JSONField(default=list)
    post_message_id = models.PositiveBigIntegerField(null=True)
    post_claim_token = models.UUIDField(null=True)
    post_claim_until = models.DateTimeField(null=True)
    youtube_id = models.CharField(max_length=11, blank=True, default="")
    youtube_live = models.BooleanField(default=False)


class TelegramVideoChat(models.Model):
    chat_id = models.BigIntegerField(primary_key=True)
    message_id = models.PositiveBigIntegerField(default=0)
    event = models.ForeignKey(LiveVoteEvent, null=True, on_delete=models.SET_NULL)


class TelegramVideoChatMessage(models.Model):
    chat = models.ForeignKey(TelegramVideoChat, on_delete=models.CASCADE)
    message_id = models.PositiveBigIntegerField()
    kind = models.CharField(max_length=9)
    message_date = models.DateTimeField()
    event = models.ForeignKey(LiveVoteEvent, null=True, on_delete=models.SET_NULL)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["chat", "message_id"], name="wote_video_chat_message_unique"),
        ]


class LiveVote(models.Model):
    recording_display_approved = models.BooleanField(default=False)

    class Choice(models.TextChoices):
        YES = "yes"
        NO = "no"
        UNCLEAR = "unclear"

    event = models.ForeignKey(LiveVoteEvent, on_delete=models.CASCADE)
    telegram_id = models.PositiveBigIntegerField()
    second = models.PositiveIntegerField()
    choice = models.CharField(max_length=7, choices=Choice.choices)
    position_seconds = models.PositiveIntegerField(null=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["event", "second", "telegram_id"], name="wote_live_one_vote_per_second"
            )
        ]
