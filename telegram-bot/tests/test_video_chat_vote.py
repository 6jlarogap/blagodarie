import io
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

from bot_test_harness import import_fresh, install_dependency_stubs


class VideoChatVoteTests(unittest.IsolatedAsyncioTestCase):
    async def test_scheduled_started_and_ended_share_one_card(self):
        install_dependency_stubs(stub_common=False)
        video_chat = import_fresh('video_chat_vote')
        event_id = str(uuid4())
        claim = str(uuid4())
        api = AsyncMock(side_effect=[
            (503, None),
            (200, {'event_id': event_id, 'status': 'pending', 'should_post': True, 'claim_token': claim}),
            (200, {'event_id': event_id, 'status': 'pending', 'should_post': True, 'claim_token': claim}),
            (503, None),
            (200, {'event_id': event_id, 'status': 'pending'}),
            (200, {'event_id': event_id, 'status': 'live', 'post_message_id': 27}),
            (200, {'event_id': event_id, 'status': 'closed', 'post_message_id': 27}),
            (200, {'event_id': None}),
        ])
        image = io.BytesIO(b'qr')
        image.name = 'vote.jpg'
        qr = AsyncMock(return_value=image)
        edit = AsyncMock()
        answer = AsyncMock(return_value=SimpleNamespace(message_id=27))
        date = datetime(2026, 12, 9, 9, tzinfo=timezone.utc)
        for kind, service_id in (('scheduled', 10), ('started', 11), ('ended', 12), ('scheduled', 10)):
            message = SimpleNamespace(
                chat=SimpleNamespace(id=-10027), date=date, message_id=service_id,
                video_chat_scheduled=SimpleNamespace(start_date=date) if kind == 'scheduled' else None,
                video_chat_started=kind == 'started', video_chat_ended=kind == 'ended',
                answer_photo=answer, bot=SimpleNamespace(edit_message_caption=edit),
            )
            await video_chat.handle_video_chat_vote(
                message, api_request=api, get_qrcode=qr, tg_token='token', username='vote_bot',
            )

        payloads = [call.kwargs['json'] for call in api.await_args_list]
        self.assertEqual(
            [payload['kind'] for payload in payloads],
            ['scheduled', 'scheduled', 'sending', 'posted', 'posted', 'started', 'ended', 'scheduled'],
        )
        self.assertEqual(payloads[0]['scheduled_at'], int(date.timestamp()))
        self.assertEqual(payloads[0]['message_date'], int(date.timestamp()))
        self.assertEqual(payloads[0], payloads[1])
        self.assertTrue(payloads[0]['attempt_id'])
        self.assertEqual(payloads[2]['claim_token'], claim)
        self.assertEqual(payloads[3], payloads[4])
        self.assertEqual(payloads[3]['post_message_id'], 27)
        self.assertEqual(payloads[3]['claim_token'], claim)
        answer.assert_awaited_once()
        qr.assert_awaited_once()
        link = f"https://t.me/vote_bot?startapp=v_{event_id.replace('-', '')}"
        self.assertEqual(answer.await_args.kwargs['reply_markup'].inline_keyboard[0][0].url, link)
        self.assertEqual(edit.await_count, 2)
        for call, title in zip(edit.await_args_list, ('Видеочат идёт', 'Видеочат завершён')):
            self.assertEqual(call.kwargs['message_id'], 27)
            self.assertEqual(call.kwargs['caption'], f'{title}\n\n{link}')
            self.assertEqual(call.kwargs['reply_markup'].inline_keyboard[0][0].url, link)

    async def test_unconfirmed_sending_releases_claim_before_telegram_call(self):
        install_dependency_stubs(stub_common=False)
        video_chat = import_fresh('video_chat_vote')
        event_id, claim = str(uuid4()), str(uuid4())
        api = AsyncMock(side_effect=[
            (200, {'event_id': event_id, 'status': 'live', 'should_post': True, 'claim_token': claim}),
            (503, None),
            (503, None),
            (200, {}),
        ])
        image = io.BytesIO(b'qr')
        image.name = 'vote.jpg'
        answer = AsyncMock()
        message = SimpleNamespace(
            chat=SimpleNamespace(id=-10027), date=datetime(2026, 12, 9, tzinfo=timezone.utc),
            message_id=10, video_chat_scheduled=None, video_chat_started=True, answer_photo=answer,
        )
        with self.assertRaisesRegex(RuntimeError, 'API returned 503'):
            await video_chat.handle_video_chat_vote(
                message, api_request=api, get_qrcode=AsyncMock(return_value=image),
                tg_token='token', username='vote_bot',
            )
        answer.assert_not_awaited()
        payloads = [call.kwargs['json'] for call in api.await_args_list]
        self.assertEqual([payload['kind'] for payload in payloads], ['started', 'sending', 'sending', 'failed'])
        self.assertEqual(payloads[3]['event_id'], event_id)
        self.assertEqual(payloads[3]['claim_token'], claim)
