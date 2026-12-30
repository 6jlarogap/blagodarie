from datetime import timedelta

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from .trust_topic_models import TrustTopic, TrustTopicDelivery


def topic_data(topic):
    if topic is None:
        return {}
    return {
        'chat_id': topic.chat_id,
        'owner_tg_id': topic.owner_tg_id,
        'thread_id': topic.thread_id,
        'enabled': topic.enabled,
        'suspended': topic.suspended,
        'access_lost': topic.access_lost,
        'revision': topic.revision,
    }


@transaction.atomic
def configure(chat_id, owner_tg_id, thread_id):
    topic, created = TrustTopic.objects.select_for_update().get_or_create(
        chat_id=chat_id,
        defaults={'owner_tg_id': owner_tg_id, 'thread_id': thread_id},
    )
    if not created:
        topic.owner_tg_id = owner_tg_id
        topic.thread_id = thread_id
        topic.enabled = True
        topic.suspended = False
        topic.access_lost = False
        topic.revision += 1
        topic.save()
    return topic_data(topic)


@transaction.atomic
def disable(chat_id):
    topic = TrustTopic.objects.select_for_update().filter(chat_id=chat_id).first()
    if topic is not None and topic.enabled:
        topic.enabled = False
        topic.revision += 1
        topic.save(update_fields=['enabled', 'revision'])
    return topic_data(topic)


@transaction.atomic
def availability(chat_id, revision, field, suspended):
    topic = TrustTopic.objects.select_for_update().filter(
        chat_id=chat_id, revision=revision, enabled=True,
    ).first()
    if topic is None or getattr(topic, field) == suspended:
        return {}
    notify = suspended and not (topic.suspended or topic.access_lost)
    setattr(topic, field, suspended)
    topic.save(update_fields=[field])
    return {**topic_data(topic), 'notify': notify}


@transaction.atomic
def reserve(chat_id, revision, source_thread_id, source_event, profile):
    topic = TrustTopic.objects.select_for_update().filter(
        chat_id=chat_id, revision=revision, enabled=True, suspended=False, access_lost=False,
    ).first()
    if topic is None or topic.thread_id == source_thread_id:
        return {}
    deliveries = TrustTopicDelivery.objects.filter(topic=topic, profile=profile)
    if deliveries.filter(source_event=source_event).exists():
        return {}
    now = timezone.now()
    recently_sent_or_reserved = deliveries.filter(
        Q(sent_at__gt=now - timedelta(hours=1))
        | Q(finished=False, reserved_at__gt=now - timedelta(hours=1)),
    ).exists()
    delivery = TrustTopicDelivery.objects.create(
        topic=topic, profile=profile, source_event=source_event,
        reserved_at=now, finished=recently_sent_or_reserved,
    )
    if recently_sent_or_reserved:
        return {}
    return {'delivery_id': delivery.pk, 'thread_id': topic.thread_id}


@transaction.atomic
def finish(chat_id, delivery_id, sent):
    TrustTopic.objects.select_for_update().get(chat_id=chat_id)
    TrustTopicDelivery.objects.filter(pk=delivery_id, topic_id=chat_id, finished=False).update(
        finished=True, sent_at=timezone.now() if sent else None,
    )
    return {}
