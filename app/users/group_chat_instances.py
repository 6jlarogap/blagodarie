import hashlib

import redis
from django.conf import settings


def _key(value):
    if not isinstance(value, str) or not 0 < len(value) <= 128 or not value.isprintable():
        return None
    return 'blagodarie:group-map:chat-instance:' + hashlib.sha256(value.encode()).hexdigest()


def _redis():
    return redis.Redis(**settings.REDIS_TOKEN_CONNECT, socket_connect_timeout=1, socket_timeout=1)


def get_group_pk(value):
    key = _key(value)
    if key is None:
        return None
    try:
        return int(_redis().get(key))
    except (redis.RedisError, TypeError, ValueError):
        return None


def bind_group(value, group_pk):
    key = _key(value)
    if key is None:
        return False
    try:
        conn = _redis()
        return bool(conn.set(key, group_pk, nx=True)) or int(conn.get(key)) == group_pk
    except (redis.RedisError, TypeError, ValueError):
        return False


def record_visit(value, user_id, fallback_pk=None, chat_id=None):
    from django.core import signing

    context = _key(value)
    cohorts = []
    if context is not None:
        cohorts.append(f'{context}:visitors')
    if fallback_pk is not None:
        cohorts.append(f'blagodarie:group-map:link:{fallback_pk}:visitors')
    if not cohorts:
        return None
    try:
        with _redis().pipeline() as pipe:
            for cohort in cohorts:
                pipe.sadd(cohort, user_id)
            pipe.sadd(_user_cohorts_key(user_id), *cohorts)
            pipe.execute()
    except redis.RedisError:
        pass
    return signing.dumps([context, user_id, fallback_pk, chat_id], salt='telegram-group-map')


def _user_cohorts_key(user_id):
    return f'blagodarie:group-map:user:{user_id}:cohorts'


def get_visited_map_users(user_id):
    try:
        conn = _redis()
        cohorts = conn.smembers(_user_cohorts_key(user_id))
        return {int(visitor) for visitor in conn.sunion(cohorts)} if cohorts else set()
    except redis.RedisError:
        return set()


def get_visitors(value, user_id, chat_id=None, *, include_source=False):
    from django.core import signing

    try:
        context, viewer_id, fallback_pk, source_chat_id = signing.loads(value, salt='telegram-group-map')
    except signing.BadSignature:
        return None
    if viewer_id != user_id or (chat_id is not None and chat_id != source_chat_id):
        return None
    try:
        conn = _redis()
        visitors = conn.smembers(f'{context}:visitors') if context is not None else set()
        if fallback_pk is not None and (context is None or not conn.exists(context)):
            visitors.update(conn.smembers(f'blagodarie:group-map:link:{fallback_pk}:visitors'))
    except redis.RedisError:
        visitors = ()
    visitor_ids = {user_id, *(int(visitor) for visitor in visitors)}
    return (visitor_ids, source_chat_id) if include_source else visitor_ids
