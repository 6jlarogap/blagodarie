"""Invalidate Meetgame views without sending profiles or pair data over Redis."""
import logging

from django.conf import settings
from redis import Redis
from redis.exceptions import RedisError


CHANNEL = 'dating:refresh'


def notify_dating():
    try:
        with Redis(**settings.REDIS_TOKEN_CONNECT) as client:
            client.publish(CHANNEL, 'refresh')
    except RedisError:
        logging.getLogger(__name__).warning('Meetgame refresh unavailable', exc_info=True)
