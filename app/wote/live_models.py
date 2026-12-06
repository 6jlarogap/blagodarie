import uuid

from django.db import models


class LiveVoteEvent(models.Model):
    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    host_telegram_id = models.PositiveBigIntegerField()
    starts_at = models.DateTimeField(null=True)
    ends_at = models.DateTimeField(null=True)
    revision = models.PositiveBigIntegerField(default=0)
    changed_second = models.PositiveIntegerField(null=True)
    recording_offset_seconds = models.FloatField(null=True)
    transcript = models.JSONField(default=list)


class LiveVote(models.Model):
    class Choice(models.TextChoices):
        YES = "yes"
        NO = "no"
        UNCLEAR = "unclear"

    event = models.ForeignKey(LiveVoteEvent, on_delete=models.CASCADE)
    telegram_id = models.PositiveBigIntegerField()
    second = models.PositiveIntegerField()
    choice = models.CharField(max_length=7, choices=Choice.choices)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["event", "second", "telegram_id"], name="wote_live_one_vote_per_second"
            )
        ]
