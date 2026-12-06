import logging

import redis
from django.conf import settings

from .models import Oauth, TgGroup


CHANNEL = 'blagodarie:group-map:point-changed'
logger = logging.getLogger(__name__)


def telegram_chat_ids(user_id, chat_ids=None):
    memberships = Oauth.objects.filter(user_id=user_id, provider=Oauth.PROVIDER_TELEGRAM)
    groups = TgGroup.objects.filter(pk__in=memberships.values('groups'))
    if chat_ids is not None:
        groups = groups.filter(chat_id__in=chat_ids)
    return set(groups.values_list('chat_id', flat=True))


def publish_map_changed(*user_ids):
    try:
        chat_ids = set()
        for user_id in user_ids:
            chat_ids.update(telegram_chat_ids(user_id))
        if chat_ids:
            with redis.Redis(**settings.REDIS_TOKEN_CONNECT, socket_connect_timeout=1, socket_timeout=1) as client:
                client.publish(CHANNEL, ','.join(map(str, chat_ids)))
    except redis.RedisError:
        logger.warning('Could not publish group map update', exc_info=True)
