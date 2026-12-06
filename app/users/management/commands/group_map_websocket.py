import asyncio
import json
import logging
import re

from asgiref.sync import sync_to_async
from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import close_old_connections
from redis import asyncio as redis
from redis.exceptions import RedisError
from rest_framework.authentication import TokenAuthentication
from rest_framework.exceptions import AuthenticationFailed
from websockets.asyncio.server import serve

from users.group_map_events import CHANNEL, telegram_chat_ids


logger = logging.getLogger(__name__)
ORIGINS = ('https://map.doverabot.ru', 'https://doverabot.ru')
VOTE_ORIGIN = 'https://api.doverabot.ru'


def subscription(frame):
    try:
        request = json.loads(frame)
    except (ValueError, TypeError):
        return None
    if not isinstance(request, dict):
        return None
    token, chats = request.get('token'), request.get('chat_ids')
    if not isinstance(token, str) or not re.fullmatch(r'[0-9a-f]{40}', token):
        return None
    if not isinstance(chats, list) or not 1 <= len(chats) <= 32:
        return None
    if any(not isinstance(chat, str) or not re.fullmatch(r'-?\d{1,19}', chat) for chat in chats):
        return None
    chat_ids = set(map(int, chats))
    if any(not -(2**63) <= chat < 2**63 for chat in chat_ids):
        return None
    return token, chat_ids


@sync_to_async
def authorized_chats(token, chat_ids):
    close_old_connections()
    try:
        user, _ = TokenAuthentication().authenticate_credentials(token)
        return telegram_chat_ids(user.pk, chat_ids)
    except AuthenticationFailed:
        return set()
    finally:
        close_old_connections()


async def relay(connections):
    while True:
        try:
            async with redis.Redis(**settings.REDIS_TOKEN_CONNECT) as client:
                async with client.pubsub() as feed:
                    await feed.subscribe(CHANNEL)
                    async for message in feed.listen():
                        if message['type'] == 'subscribe':
                            for connection in connections:
                                if connection.allowed:
                                    connection.update.set()
                        elif message['type'] == 'message':
                            data = message['data']
                            if isinstance(data, bytes):
                                data = data.decode('ascii', errors='replace')
                            try:
                                chats = set(map(int, data.split(',')))
                            except ValueError:
                                continue
                            for connection in connections:
                                if connection.allowed & chats:
                                    connection.update.set()
        except RedisError:
            logger.warning('Group map Redis subscription disconnected', exc_info=True)
            await asyncio.sleep(2)


class Connection:
    def __init__(self, socket):
        self.socket = socket
        self.update = asyncio.Event()
        self.version = 0
        self.chats = set()
        self.allowed = set()

    async def read(self):
        async for frame in self.socket:
            requested = subscription(frame)
            if requested is None:
                await self.socket.close(1008)
                return
            self.token, self.chats = requested
            self.version += 1
            self.update.set()

    async def write(self):
        last_version = 0
        while True:
            try:
                await asyncio.wait_for(self.update.wait(), timeout=10 if last_version == 0 else 30)
                refresh = True
            except asyncio.TimeoutError:
                refresh = False
            self.update.clear()
            version = self.version
            if version == 0:
                await self.socket.close(1008)
                return
            allowed = await authorized_chats(self.token, self.chats)
            if version != self.version:
                continue
            previous, self.allowed = self.allowed, allowed
            if version != last_version or previous != allowed:
                await self.socket.send(json.dumps({'type': 'subscribed', 'chat_ids': sorted(map(str, allowed))}))
            elif refresh and allowed:
                await self.socket.send('{"type":"points_changed"}')
            last_version = version


async def run(port):
    connections = set()

    async def handler(socket):
        if socket.request.headers.get('Origin') == VOTE_ORIGIN:
            from wote.live_events import serve_votes
            await serve_votes(socket)
            return
        connection = Connection(socket)
        connections.add(connection)
        tasks = [asyncio.create_task(connection.read()), asyncio.create_task(connection.write())]
        try:
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                task.result()
        finally:
            connections.remove(connection)
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    async with serve(handler, '127.0.0.1', port, origins=(*ORIGINS, VOTE_ORIGIN), max_size=4096):
        await relay(connections)


class Command(BaseCommand):
    help = 'Serve group-map point invalidations over WebSocket'

    def add_arguments(self, parser):
        parser.add_argument('--port', type=int, default=8002)

    def handle(self, **options):
        asyncio.run(run(options['port']))
