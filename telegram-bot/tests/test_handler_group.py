import sys
import types
import unittest
from unittest import mock

from bot_test_harness import import_fresh, install_dependency_stubs, RouterStub


class GroupWelcomeTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        install_dependency_stubs(stub_common=False)
        RouterStub.my_chat_member = RouterStub.message
        RouterStub.chat_join_request = RouterStub.message
        sys.modules['aiogram.types'].ChatMemberUpdated = type('ChatMemberUpdated', (), {})
        sys.modules['aiogram.types'].ChatJoinRequest = type('ChatJoinRequest', (), {})
        sys.modules['youtube_upload'] = types.SimpleNamespace(upload_video=None)
        sys.modules['handler_offer'] = types.SimpleNamespace(Offer=object)
        self.group = import_fresh('handler_group')
        self.group.bot_data.id = 42
        self.group.bot = types.SimpleNamespace(pin_chat_message=mock.AsyncMock())
        self.chat = types.SimpleNamespace(id=-100, title='Group', type='group', username=None)
        self.sent = types.SimpleNamespace(message_id=9)

    async def run_update(self, old='left', new='administrator', can_pin=True, sent=True, register_error=False):
        update = types.SimpleNamespace(
            old_chat_member=types.SimpleNamespace(status=old),
            new_chat_member=types.SimpleNamespace(status=new, user=types.SimpleNamespace(id=42), can_pin_messages=can_pin),
            chat=self.chat, from_user=types.SimpleNamespace(id=1, is_bot=False),
        )
        register = mock.AsyncMock(side_effect=RuntimeError('registration failed')) if register_error else mock.AsyncMock(return_value=(200, {}))
        send = mock.AsyncMock(return_value=self.sent if sent else None)
        with mock.patch.object(self.group.Misc, 'post_tg_user', register), \
             mock.patch.object(self.group.TgGroupMember, 'add', mock.AsyncMock()), \
             mock.patch.object(self.group.TgGroup, 'post', mock.AsyncMock(return_value=(200, {}))), \
             mock.patch.object(self.group.Misc, 'send_pin_group_message', send):
            await self.group.handle_bot_status_update(update)
        return send

    async def test_initial_status_and_pin_rights(self):
        for new, right, sent, should_pin in [('member', False, True, False), ('administrator', False, True, False), ('administrator', True, True, True), ('administrator', True, False, False)]:
            with self.subTest(new=new, right=right, sent=sent):
                self.group.bot.pin_chat_message.reset_mock()
                send = await self.run_update(new=new, can_pin=right, sent=sent)
                send.assert_awaited_once()
                if should_pin:
                    self.group.bot.pin_chat_message.assert_awaited_once_with(chat_id=-100, message_id=9, disable_notification=True)
                else:
                    self.group.bot.pin_chat_message.assert_not_awaited()

    async def test_pin_failure_and_registration_failure_keep_greeting(self):
        self.group.bot.pin_chat_message.side_effect = self.group.TelegramBadRequest('pin failed')
        with self.assertLogs(level='ERROR') as logs:
            send = await self.run_update(register_error=True)
        send.assert_awaited_once()
        self.assertIn('registration failed', '\n'.join(logs.output))
        self.assertIn('pin failed', '\n'.join(logs.output))

    async def test_promotion_and_repeat_do_not_send(self):
        for old, new in [('member', 'administrator'), ('administrator', 'administrator')]:
            send = await self.run_update(old=old, new=new)
            send.assert_not_awaited()
            self.group.bot.pin_chat_message.assert_not_awaited()

    async def test_migration_awaits_new_pin_content(self):
        sender = types.SimpleNamespace(id=42, first_name='Bot', last_name='', is_bot=True)
        message = types.SimpleNamespace(chat=self.chat, from_user=sender, message_id=1,
            message_thread_id=None, text=None, caption=None, content_type='text', media_group_id=None,
            is_topic_message=False, migrate_to_chat_id=None, migrate_from_chat_id=-99)
        self.group.bot.edit_message_text = mock.AsyncMock()
        content_types = types.SimpleNamespace(**{name: name for name in ('NEW_CHAT_PHOTO', 'NEW_CHAT_TITLE',
            'DELETE_CHAT_PHOTO', 'PINNED_MESSAGE', 'FORUM_TOPIC_CREATED', 'FORUM_TOPIC_CLOSED',
            'FORUM_TOPIC_REOPENED', 'FORUM_TOPIC_EDITED', 'GENERAL_FORUM_TOPIC_HIDDEN', 'GENERAL_FORUM_TOPIC_UNHIDDEN')})
        with mock.patch.object(self.group, 'ContentType', content_types), \
             mock.patch.object(self.group.redis, 'Redis', return_value=None, create=True), \
             mock.patch.object(self.group.TgGroup, 'put', mock.AsyncMock(return_value=(200, {'pin_message_id': 9}))), \
             mock.patch.object(self.group.Misc, 'make_pin_group_message', mock.AsyncMock(return_value=('pin', 'markup'))) as make_pin:
            await self.group.process_group_message(message, None)
        make_pin.assert_awaited_once_with(self.chat)
        self.group.bot.edit_message_text.assert_awaited_once_with(chat_id=-99, message_id=9, text='pin', reply_markup='markup')
