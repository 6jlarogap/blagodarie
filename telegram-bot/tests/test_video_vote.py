import io
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from bot_test_harness import import_fresh, install_dependency_stubs


class VoteCardTests(unittest.IsolatedAsyncioTestCase):
    async def test_private_card_shares_same_event_as_organizer_button(self):
        install_dependency_stubs(stub_common=False)
        handler = import_fresh('handler_bot')
        event_id = uuid4()
        message = SimpleNamespace(from_user=SimpleNamespace(id=42), answer_photo=AsyncMock())
        image = io.BytesIO(b'qr')
        image.name = 'vote.jpg'
        with patch.object(handler.Misc, 'api_request', new_callable=AsyncMock) as api, \
                patch.object(handler.Misc, 'get_qrcode', new_callable=AsyncMock) as qr, \
                patch.object(handler.settings, 'API_HOST', 'http://127.0.0.1:8000'):
            api.return_value = (201, {'public_id': str(event_id)})
            qr.return_value = image
            await handler.cmd_video_vote(message)
        api.assert_awaited_once_with(path='/api/video-vote/events/', method='post',
                                     json={'tg_token': handler.settings.TOKEN, 'host_telegram_id': 42})
        link = f'https://t.me/{handler.bot_data.username}?startapp=v_{event_id.hex}'
        self.assertEqual(qr.await_args.args[1], link)
        photo = message.answer_photo.await_args.kwargs
        self.assertIn(link, photo['caption'])
        button = photo['reply_markup'].inline_keyboard[0][0]
        self.assertEqual(button.url, link)

    async def test_video_vote_interrupt_clears_state_and_creates_card(self):
        install_dependency_stubs(stub_common=False)
        handler = import_fresh('handler_bot')
        message = SimpleNamespace(
            text='/videovote', content_type=handler.ContentType.TEXT,
            from_user=SimpleNamespace(id=42), reply=AsyncMock(), answer_photo=AsyncMock(),
        )
        state = SimpleNamespace(clear=AsyncMock())
        image = io.BytesIO(b'qr')
        image.name = 'vote.jpg'
        with patch.object(handler.Misc, 'api_request', new=AsyncMock(
            return_value=(201, {'public_id': str(uuid4())}),
        )) as api, patch.object(handler.Misc, 'get_qrcode', new=AsyncMock(return_value=image)):
            await handler.interrupt_command(message, state)

        state.clear.assert_awaited_once_with()
        api.assert_awaited_once_with(path='/api/video-vote/events/', method='post',
                                     json={'tg_token': handler.settings.TOKEN, 'host_telegram_id': 42})
        message.answer_photo.assert_awaited_once()

    async def test_video_vote_passes_supported_youtube_urls_and_modes(self):
        install_dependency_stubs(stub_common=False)
        handler = import_fresh('handler_bot')
        video_id = 'abc_def-123'
        for command, live in (
            (f'https://www.youtube.com/watch?feature=share&v={video_id}', False),
            (f'youtu.be/{video_id}?si=share', False),
            (f'https://m.youtube.com/shorts/{video_id}', False),
            (f'https://youtube.com/embed/{video_id}', False),
            (f'https://youtube.com/live/{video_id}', True),
            (f'video https://youtube.com/live/{video_id}', False),
            (f'live https://youtu.be/{video_id}', True),
        ):
            with self.subTest(command=command):
                message = SimpleNamespace(
                    text=f'/videovote {command}', from_user=SimpleNamespace(id=42), answer_photo=AsyncMock(),
                )
                image = io.BytesIO(b'qr')
                image.name = 'vote.jpg'
                with patch.object(handler.Misc, 'api_request', new=AsyncMock(
                    return_value=(201, {'public_id': str(uuid4())}),
                )) as api, patch.object(handler.Misc, 'get_qrcode', new=AsyncMock(return_value=image)):
                    await handler.cmd_video_vote(message)
                self.assertEqual(api.await_args.kwargs['json'], {
                    'tg_token': handler.settings.TOKEN, 'host_telegram_id': 42,
                    'youtube_id': video_id, 'youtube_live': live,
                })
                message.answer_photo.assert_awaited_once()

    async def test_video_vote_rejects_bad_urls_without_creating_event(self):
        install_dependency_stubs(stub_common=False)
        handler = import_fresh('handler_bot')
        for command in (
            'https://youtu.be.evil.example/abc_def-123',
            'https://youtu.be@evil.example/abc_def-123',
            'https://youtu.be/abc_def-1234',
            'https://youtu.be/abcdefghijé',
            'https://youtube.com/watch?v=abc_def-123&v=abcdefghijk',
            'https://youtube.com/embed/abc_def-123/unexpected',
            'https://[bad-url/abc_def-123',
            'live https://youtu.be/abc_def-123 trailing',
        ):
            with self.subTest(command=command):
                message = SimpleNamespace(
                    text=f'/videovote {command}', from_user=SimpleNamespace(id=42), answer=AsyncMock(),
                )
                with patch.object(handler.Misc, 'api_request', new_callable=AsyncMock) as api:
                    await handler.cmd_video_vote(message)
                api.assert_not_awaited()
                message.answer.assert_awaited_once()
