from django.db import models


class TrustTopic(models.Model):
    chat_id = models.BigIntegerField(primary_key=True)
    thread_id = models.BigIntegerField()
    owner_tg_id = models.BigIntegerField()
    enabled = models.BooleanField(default=True)
    suspended = models.BooleanField(default=False)
    access_lost = models.BooleanField(default=False)
    revision = models.PositiveIntegerField(default=1)


class TrustTopicDelivery(models.Model):
    topic = models.ForeignKey(TrustTopic, on_delete=models.CASCADE)
    profile = models.ForeignKey('users.Profile', on_delete=models.CASCADE)
    source_event = models.CharField(max_length=32)
    reserved_at = models.DateTimeField()
    sent_at = models.DateTimeField(null=True)
    finished = models.BooleanField(default=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=('topic', 'profile', 'source_event'), name='trust_topic_source_once',
            ),
        ]
        indexes = [models.Index(fields=('topic', 'profile', '-sent_at'), name='trust_topic_recent_delivery')]


class TrustTopicCallback(models.Model):
    query_id = models.CharField(max_length=64, primary_key=True)
    result = models.JSONField(default=dict)
