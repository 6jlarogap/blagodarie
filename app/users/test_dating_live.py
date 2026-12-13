import asyncio
import json
from unittest.mock import AsyncMock, MagicMock, patch

from django.test import SimpleTestCase

from .management.commands import group_map_websocket as live


class DatingLiveTests(SimpleTestCase):
    async def test_authenticated_updates_only_invalidate(self):
        socket = MagicMock()
        socket.__aiter__.return_value = [json.dumps({'type': 'dating', 'token': 'a' * 40})]
        socket.send = AsyncMock()
        socket.close = AsyncMock()
        connection = live.Connection(socket)
        await connection.read()
        socket.send.side_effect = lambda _: connection.update.set()
        auth = AsyncMock(side_effect=[True, True, False])
        with patch.object(live, 'dating_authorized', auth):
            await asyncio.wait_for(connection.write(), 1)
        self.assertEqual([json.loads(call.args[0]) for call in socket.send.await_args_list],
                         [{'type': 'subscribed'}, {'type': 'refresh'}])
        socket.close.assert_awaited_once_with(1008)

    async def test_malformed_token_cannot_subscribe(self):
        socket = MagicMock()
        socket.__aiter__.return_value = ['{"type":"dating","token":"short"}']
        socket.close = AsyncMock()
        connection = live.Connection(socket)
        await connection.read()
        socket.close.assert_awaited_once_with(1008)
        self.assertFalse(connection.dating)
