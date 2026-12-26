import asyncio
import json
from uuid import UUID

from asgiref.sync import sync_to_async
from django.conf import settings
from django.db import close_old_connections
from redis import Redis
from redis import asyncio as async_redis
from redis.exceptions import RedisError


def channel(event_id):
    return 'video_vote:' + str(event_id)


def publish_event_change(event_id):
    try:
        options = dict(settings.REDIS_TOKEN_CONNECT, socket_connect_timeout=1, socket_timeout=1)
        with Redis(**options) as client:
            client.publish(channel(event_id), 'changed')
    except RedisError:
        # Subscribers also reconcile the durable revision after a quiet interval.
        pass


@sync_to_async
def change_payload(event_id, previous):
    from .live_models import LiveVoteEvent
    from .live_views import live_counts

    close_old_connections()
    try:
        event = LiveVoteEvent.objects.filter(public_id=event_id).first()
        if event is None or (event.youtube_id and not event.youtube_live):
            return None
        if event.revision == previous:
            return {}
        second = event.changed_second
        counts = live_counts(event, second)[0] if second is not None else None
        return {'type': 'video_vote_changed', 'revision': event.revision,
                'second': second, 'counts': counts}
    finally:
        close_old_connections()


async def serve_votes(socket):
    from .live_views import telegram_user_id

    try:
        frame = json.loads(await asyncio.wait_for(socket.recv(), timeout=10))
        if not isinstance(frame, dict) or frame.get('type') != 'video_vote':
            raise ValueError
        event_id = UUID(str(frame.get('event_id')))
        raw = frame.get('init_data')
        if not isinstance(raw, str) or not await sync_to_async(telegram_user_id)(raw):
            raise ValueError
    except (ValueError, TypeError, asyncio.TimeoutError):
        await socket.close(1008)
        return

    try:
        async with async_redis.Redis(**settings.REDIS_TOKEN_CONNECT) as client:
            async with client.pubsub() as feed:
                await feed.subscribe(channel(event_id))
                previous = None
                while socket.close_code is None:
                    payload = await change_payload(event_id, previous)
                    if payload is None:
                        await socket.close(1008)
                        return
                    if payload:
                        await socket.send(json.dumps(payload))
                        previous = payload['revision']
                    await feed.get_message(ignore_subscribe_messages=True, timeout=15)
    except RedisError:
        await socket.close(1013)
