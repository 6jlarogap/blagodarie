import types
import unittest
from unittest import mock

from bot_test_harness import FakeBot, import_fresh, install_dependency_stubs


class MeetgameLaunchTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        install_dependency_stubs(stub_common=False)
        self.handler = import_fresh('handler_bot')

    async def test_meet_opens_game_without_joining(self):
        message = types.SimpleNamespace(answer=mock.AsyncMock())
        misc = self.handler.Misc
        with mock.patch.object(misc, 'post_tg_user', new_callable=mock.AsyncMock) as post_user, (
            mock.patch.object(self.handler, 'process_meet_from_deeplink_and_command',
                              new_callable=mock.AsyncMock)
        ) as join, mock.patch.object(misc, 'make_launch_button', wraps=misc.make_launch_button) as launch:
            await self.handler.cmd_meet(message, None)

        post_user.assert_not_awaited()
        join.assert_not_awaited()
        self.assertIn('dating=1', launch.call_args.kwargs['redirect_path'])
        keyboard = message.answer.await_args.kwargs['reply_markup']
        button = keyboard.inline_keyboard[0][0]
        self.assertEqual(button.text, 'Открыть Meetgame')
        self.assertIn('dating=1', button.kwargs['web_app']['url'])


class MeetgameChatInviteTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        install_dependency_stubs(stub_common=False)
        self.handler = import_fresh('handler_callbacks')
        self.handler.bot = FakeBot()
        self.callback = types.SimpleNamespace(
            from_user=types.SimpleNamespace(id=5454),
            message=types.SimpleNamespace(chat=types.SimpleNamespace(id=-123)),
            answer=mock.AsyncMock(),
        )

    async def test_shared_lobby_url_generates_qr_in_the_origin_chat(self):
        profile = {'uuid': 'profile-uuid', 'has_bank': False}
        url = 'https://t.me/DoveraBot?startapp=example'
        qr = types.SimpleNamespace(getvalue=lambda: b'qr', name='invite.jpg')
        misc = self.handler.Misc
        with mock.patch.object(misc, 'post_tg_user', return_value=(200, profile)) as post_user, (
            mock.patch.object(misc, 'api_request', return_value=(200, {'url': url}))
        ) as request, mock.patch.object(misc, 'get_qrcode', return_value=qr) as get_qrcode:
            await self.handler.cbq_meet_invite(self.callback, None)

        self.callback.answer.assert_awaited_once()
        post_user.assert_awaited_once_with(self.callback.from_user)
        request.assert_awaited_once_with(
            path='/api/group/evening/dating/invite/bot/',
            method='post',
            data={'tg_token': self.handler.settings.TOKEN, 'tg_uid': 5454},
        )
        get_qrcode.assert_awaited_once_with(profile, url)
        self.assertEqual(len(self.handler.bot.sent_photos), 1)
        chat_id, _, caption, _, _ = self.handler.bot.sent_photos[0]
        self.assertEqual(chat_id, -123)
        self.assertIn(url, caption)

    async def test_auth_failure_does_not_request_invitation(self):
        misc = self.handler.Misc
        with mock.patch.object(misc, 'post_tg_user', return_value=(403, None)), (
            mock.patch.object(misc, 'api_request', new_callable=mock.AsyncMock)
        ) as request:
            await self.handler.cbq_meet_invite(self.callback, None)

        request.assert_not_awaited()
        self.assert_chat_error()

    async def test_failed_or_missing_url_does_not_send_qr(self):
        misc = self.handler.Misc
        for response in ((500, None), (200, {})):
            with self.subTest(response=response):
                self.handler.bot.sent_messages.clear()
                with mock.patch.object(misc, 'post_tg_user', return_value=(200, {})), (
                    mock.patch.object(misc, 'api_request', return_value=response)
                ), mock.patch.object(misc, 'get_qrcode', new_callable=mock.AsyncMock) as qr:
                    await self.handler.cbq_meet_invite(self.callback, None)

                qr.assert_not_awaited()
                self.assert_chat_error()

    def assert_chat_error(self):
        self.assertEqual(self.handler.bot.sent_photos, [])
        self.assertEqual(
            self.handler.bot.sent_messages,
            [(-123, self.handler.Misc.MSG_ERROR_API, None, {})],
        )
