import io
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from uuid import UUID, uuid4

from bot_test_harness import import_fresh, install_dependency_stubs


class VoteCardTests(unittest.IsolatedAsyncioTestCase):
    async def test_youtube_controls_markers_only_log_stage_busy_and_result(self):
        from bot_test_harness import FakeMessage, FakeState

        install_dependency_stubs(stub_common=False)
        handler = import_fresh('handler_bot')
        ordinary = FakeMessage(text='обычное сообщение')
        link = FakeMessage(text='https://youtu.be/nb4xWwnbsYM')
        continuation = AsyncMock()
        with (
            patch.object(handler.settings, 'VOTE_URL', 'https://vote.example', create=True),
            patch.object(handler.settings, 'GRAPH_HOST', 'https://graph.example', create=True),
            patch.object(handler.settings, 'MAP_HOST', 'https://map.example', create=True),
            patch.object(handler.Misc, 'post_tg_user', new=AsyncMock(return_value=(200, {}))),
            patch.object(handler.Misc, 'make_login_url'),
            patch.object(handler.Misc, 'make_launch_button'),
            self.assertLogs(level='INFO') as captured,
        ):
            await handler.trace_youtube_controls(continuation, ordinary, {})
            await handler.trace_youtube_controls(continuation, link, {'raw_state': 'busy'})
            await handler.trace_youtube_controls(continuation, link, {})
            await handler.message_to_bot(link, FakeState())
            with patch.object(link, 'reply', new=AsyncMock(side_effect=RuntimeError('private exception'))):
                with self.assertRaisesRegex(RuntimeError, 'private exception'):
                    await handler.answer_youtube_message(
                        link, 'nb4xWwnbsYM', link.text, offer_controls=True,
                    )

        self.assertEqual(continuation.await_count, 3)
        messages = [record.getMessage() for record in captured.records]
        self.assertEqual([message for message in messages if message.startswith('youtube_controls ')], [
            'youtube_controls stage=received busy=True',
            'youtube_controls stage=received busy=False',
            'youtube_controls stage=selected busy=False',
            'youtube_controls stage=send busy=False result=ok',
            'youtube_controls stage=send busy=False result=error',
        ])
    async def test_youtube_reply_builds_a_webapp_button_and_preserves_old_buttons(self):
        from bot_test_harness import FakeMessage

        install_dependency_stubs(stub_common=False)
        handler = import_fresh('handler_bot')
        youtube_link = "https://youtu.be/YTCcR93y3d0"
        message = FakeMessage(text=youtube_link)
        launch_id = UUID('12345678-1234-4234-8234-123456789abc')
        with (
            patch.object(handler.settings, "API_HOST", "http://blagodarie:8000"),
            patch("uuid.uuid4", return_value=launch_id),
            patch.object(handler.settings, "VOTE_URL", "https://vote.example", create=True),
            patch.object(handler.settings, "GRAPH_HOST", "https://graph.example", create=True),
            patch.object(handler.settings, "MAP_HOST", "https://map.example", create=True),
            patch.object(handler.Misc, "make_login_url", return_value="https://graph.example/login"),
            patch.object(handler.Misc, "make_mini_app_url", side_effect=lambda path: path),
            patch.object(handler.Misc, "api_request", new_callable=AsyncMock) as api,
        ):
            await handler.answer_youtube_message(
                message, "YTCcR93y3d0", youtube_link, offer_controls=True,
            )
            await handler.answer_youtube_message(message, "YTCcR93y3d0", youtube_link)
        controls, legacy = (reply.reply_markup.inline_keyboard for reply in message.replies)
        self.assertEqual(sum(map(len, legacy)), 3)
        self.assertEqual(
            [[vars(button) for button in row] for row in controls[1:]],
            [[vars(button) for button in row] for row in legacy],
        )
        self.assertEqual(
            controls[0][0].kwargs["web_app"]["url"],
            f"https://api.doverabot.ru/api/video-vote/setup/{launch_id}/YTCcR93y3d0/",
        )
        api.assert_not_awaited()

    async def test_idle_message_offers_controls_only_for_one_supported_video(self):
        from bot_test_harness import FakeMessage, FakeState

        install_dependency_stubs(stub_common=False)
        handler = import_fresh('handler_bot')
        youtube_link = "https://youtu.be/YTCcR93y3d0"
        with (
            patch.object(handler.Misc, "post_tg_user", new=AsyncMock(return_value=(200, {}))),
            patch.object(handler.Misc, "get_youtube_id", return_value=("YTCcR93y3d0", youtube_link)),
            patch.object(handler, "answer_youtube_message", new_callable=AsyncMock) as answer,
        ):
            for text, expected in (
                (youtube_link, True),
                ("https://youtube.com/live/YTCcR93y3d0", True),
                ("https://youtube.com/watch?v=YTCcR93y3d0&list=Playlist", False),
                ("https://youtube.com.evil.example/watch?v=YTCcR93y3d0", False),
                (f"{youtube_link} {youtube_link}", False),
            ):
                with self.subTest(text=text):
                    answer.reset_mock()
                    message = FakeMessage(text=text)
                    await handler.message_to_bot(message, FakeState())
                    answer.assert_awaited_once()
                    self.assertEqual(answer.await_args.kwargs.get("offer_controls", False), expected)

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
