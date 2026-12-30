import sys
from types import ModuleType, SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

from bot_test_harness import import_fresh, install_dependency_stubs


def load_handler():
    with patch.dict(sys.modules):
        install_dependency_stubs()
        sys.modules['handler_bot'].cmd_start = AsyncMock()
        exceptions = ModuleType('aiogram.exceptions')
        exceptions.__dict__.update(sys.modules['aiogram.exceptions'].__dict__)
        exceptions.TelegramForbiddenError = type('TelegramForbiddenError', (exceptions.TelegramAPIError,), {})
        exceptions.TelegramRetryAfter = type('TelegramRetryAfter', (exceptions.TelegramAPIError,), {})
        sys.modules['aiogram.exceptions'] = exceptions
        types = ModuleType('aiogram.types')
        types.__dict__.update(sys.modules['aiogram.types'].__dict__)
        for name in ('KeyboardButton', 'KeyboardButtonRequestChat', 'ReplyKeyboardMarkup', 'ReplyKeyboardRemove'):
            setattr(types, name, SimpleNamespace)
        sys.modules['aiogram.types'] = types
        module = import_fresh('handler_trust_topic')
    module.Misc = SimpleNamespace(post_tg_user=AsyncMock())
    return module


class TrustTopicDeliveryTests(IsolatedAsyncioTestCase):
    def setUp(self):
        self.module = load_handler()
        self.chat = SimpleNamespace(id=-10012345, type='supergroup', username=None, is_forum=True, title='Test forum')
        self.topic = dict(chat_id=self.chat.id, thread_id=41, enabled=True, suspended=False, access_lost=False, revision=1)
        self.bot = SimpleNamespace(
            me=AsyncMock(return_value=SimpleNamespace(username='trustbot')),
            send_message=AsyncMock(return_value=SimpleNamespace(message_thread_id=41)),
            get_chat=AsyncMock(return_value=self.chat), get_chat_member=AsyncMock(),
        )
        self.actor = SimpleNamespace(id=14, is_bot=False, full_name='Отправитель')
        self.origin = SimpleNamespace(id=15, is_bot=False, full_name='Автор')
        self.seen = set()
        self.module.trust_api = AsyncMock(side_effect=self.api)
        self.module.Misc.post_tg_user.side_effect = lambda person, **kwargs: (
            200, {'uuid': str(person.id), 'trust_count': 11},
        )

    async def test_pending_link_dialog_has_manual_and_navigation_exits(self):
        handler = load_handler()
        message = SimpleNamespace(text='/start 1c704439-649a-4a63-93f5-04b4b74436db', answer=AsyncMock())
        state = SimpleNamespace(clear=AsyncMock())
        await handler.trust_topic_link_start(message, state)
        state.clear.assert_awaited_once_with()
        handler.cmd_start.assert_awaited_once_with(message, state)

        state = SimpleNamespace(clear=AsyncMock())
        await handler.trust_topic_link_cancel(message, state)
        state.clear.assert_awaited_once_with()
        message.answer.assert_awaited_with('Настройка отменена.')

        forum = SimpleNamespace(id=-10012345, username=None, title='Форум')
        await handler.answer_with_forum(message, 'Пришлите ссылку.', forum, cancel=True)
        markup = message.answer.await_args.kwargs['reply_markup']
        self.assertEqual(markup.inline_keyboard[-1][0].callback_data, 'ttc_cancel')

        state = SimpleNamespace(clear=AsyncMock())
        callback = SimpleNamespace(message=message, answer=AsyncMock())
        await handler.trust_topic_link_cancel_button(callback, state)
        state.clear.assert_awaited_once_with()
        callback.answer.assert_awaited_once_with()

    async def test_commands_cancel_pending_link_before_starting_another_dialog(self):
        handler = load_handler()
        for text in ('/ya', '/help', '/unknown'):
            with self.subTest(text=text):
                message = SimpleNamespace(text=text)
                state = SimpleNamespace(clear=AsyncMock())

                async def dispatch(command, context):
                    context.clear.assert_awaited_once_with()
                    context.next_dialog = command.text

                with patch.object(handler, 'is_it_command', dispatch):
                    await handler.trust_topic_link_command(message, state)
                self.assertEqual(state.next_dialog, text)
                state.clear.assert_awaited_once_with()

    async def test_trust_api_sends_configure_and_reserve_as_json(self):
        module = load_handler()
        api_request = AsyncMock(side_effect=[
            (200, {'thread_id': 41}),
            (200, {'delivery_id': 7, 'thread_id': 41}),
        ])
        module.Misc.api_request = api_request
        token = 'unit-test-token'
        with patch.object(module.settings, 'TOKEN', token):
            configured = await module.trust_api('configure', chat_id=-10012345, owner_tg_id=14, thread_id=41)
            reserved = await module.trust_api(
                'reserve', chat_id=-10012345, revision=1, source_thread_id=73,
                source_event='m99', profile_uuid='123e4567-e89b-12d3-a456-426614174000',
            )

        self.assertEqual(configured, {'thread_id': 41})
        self.assertEqual(reserved, {'delivery_id': 7, 'thread_id': 41})
        self.assertEqual(api_request.await_count, 2)
        self.assertEqual(api_request.await_args_list[0].kwargs, {
            'path': '/api/bot/trust-topic', 'method': 'post',
            'json': {'tg_token': token, 'action': 'configure', 'chat_id': -10012345, 'owner_tg_id': 14, 'thread_id': 41},
        })
        self.assertEqual(api_request.await_args_list[1].kwargs, {
            'path': '/api/bot/trust-topic', 'method': 'post',
            'json': {
                'tg_token': token, 'action': 'reserve', 'chat_id': -10012345, 'revision': 1,
                'source_thread_id': 73, 'source_event': 'm99',
                'profile_uuid': '123e4567-e89b-12d3-a456-426614174000',
            },
        })

    async def api(self, action, **data):
        if action == 'get':
            return self.topic
        if action == 'reserve':
            key = data['source_event'], data['profile_uuid']
            if key not in self.seen:
                self.seen.add(key)
                return {'delivery_id': len(self.seen), 'thread_id': self.topic['thread_id']}
        return {}

    def message(self, **overrides):
        return SimpleNamespace(**{
            'bot': self.bot, 'chat': self.chat, 'from_user': self.actor, 'sender_chat': None,
            'message_id': 99, 'message_thread_id': None, 'content_type': 'text', 'forward_origin': None,
            'media_group_id': None, 'forum_topic_closed': None, 'forum_topic_reopened': None, **overrides,
        })

    def posted_ids(self):
        calls = self.module.Misc.post_tg_user.await_args_list
        self.assertTrue(all(call.kwargs == {'did_bot_start': False} for call in calls))
        return [call.args[0].id for call in calls]

    async def test_forwarded_author_and_sender_have_separate_cards(self):
        forward = self.module.MessageOriginUser()
        forward.sender_user = self.origin
        await self.module.trust_topic_message(self.message(forward_origin=forward, message_thread_id=38))
        self.assertEqual(self.posted_ids(), [14, 15])
        for call in self.bot.send_message.await_args_list:
            self.assertEqual(call.args[0], self.chat.id)
            self.assertEqual(call.kwargs['message_thread_id'], 41)
            self.assertNotIn('reply_parameters', call.kwargs)
            self.assertNotIn('reply_to_message_id', call.kwargs)
            source = call.kwargs['reply_markup'].inline_keyboard[0][1]
            self.assertEqual((source.text, source.url), ('К сообщению', 'https://t.me/c/12345/38/99'))
        self.assertEqual(self.bot.send_message.await_count, 2)

    async def test_hidden_and_channel_origins_and_self_forward_keep_only_sender(self):
        self_forward = self.module.MessageOriginUser()
        self_forward.sender_user = self.actor
        for message_id, origin in enumerate((SimpleNamespace(type='hidden_user'), SimpleNamespace(type='channel'),
                                            self_forward), start=10):
            await self.module.trust_topic_message(self.message(message_id=message_id, forward_origin=origin))
        self.assertEqual(self.posted_ids(), [14, 14, 14])
        self.assertEqual(self.bot.send_message.await_count, 3)

    async def test_album_is_one_event_and_any_human_content_counts(self):
        await self.module.trust_topic_message(self.message(content_type='photo', media_group_id='935'))
        await self.module.trust_topic_message(self.message(content_type='photo', media_group_id='935', message_id=100))
        await self.module.trust_topic_message(self.message(content_type='voice', message_id=101))
        await self.module.trust_topic_message(self.message(content_type='sticker', message_id=102))
        self.assertEqual(self.seen, {('a935', '14'), ('m101', '14'), ('m102', '14')})
        self.assertEqual(self.bot.send_message.await_count, 3)

    async def test_definite_topic_failure_and_uncertainty_never_fallback_or_resend(self):
        for message_id, error in (
            (100, self.module.TelegramBadRequest('message thread not found')),
            (101, self.module.TelegramAPIError('network timeout')),
            (102, self.module.TelegramRetryAfter('rate limited')),
        ):
            self.bot.send_message.side_effect = error
            message = self.message(message_id=message_id)
            await self.module.trust_topic_message(message)
            await self.module.trust_topic_message(message)
        self.assertEqual(self.bot.send_message.await_count, 3)
        self.assertTrue(all(call.kwargs['message_thread_id'] == 41 for call in self.bot.send_message.await_args_list))
        operations = self.module.trust_api.await_args_list
        self.assertEqual(sum(call.args == ('finish',) and call.kwargs['sent'] == 0 for call in operations), 2)
        self.assertEqual(sum(call.args == ('availability',) and call.kwargs['field'] == 'suspended' for call in operations), 1)

    async def test_forbidden_delivery_suspends_access_and_finishes_refusal(self):
        self.bot.send_message.side_effect = self.module.TelegramForbiddenError('bot is not a member')
        await self.module.trust_topic_message(self.message())
        self.module.trust_api.assert_any_await(
            'availability', chat_id=self.chat.id, revision=1, field='access_lost', suspended=1,
        )
        self.module.trust_api.assert_any_await('finish', chat_id=self.chat.id, delivery_id=1, sent=0)
        self.bot.send_message.assert_awaited_once()

    async def test_no_delivery_for_nonhuman_disabled_or_target_thread(self):
        await self.module.trust_topic_message(self.message(content_type='new_chat_members'))
        await self.module.trust_topic_message(self.message(sender_chat=self.chat))
        await self.module.trust_topic_message(self.message(from_user=SimpleNamespace(is_bot=True)))
        self.module.trust_api.assert_not_called()
        self.topic['enabled'] = False
        await self.module.trust_topic_message(self.message())
        self.module.trust_api.assert_awaited_once_with('get', chat_id=self.chat.id)
        self.topic['enabled'] = True
        await self.module.trust_topic_message(self.message(message_thread_id=41))
        self.module.Misc.post_tg_user.assert_not_called()
        self.bot.send_message.assert_not_called()

    async def test_only_current_owner_of_forum_authorizes_settings(self):
        self.bot.get_chat_member.side_effect = [SimpleNamespace(status='creator'), SimpleNamespace(status='administrator')]
        self.assertIs(await self.module.owned_forum(self.bot, self.chat.id, 14), self.chat)
        self.assertIsNone(await self.module.owned_forum(self.bot, self.chat.id, 14))

    async def test_setup_warns_when_bot_cannot_read_ordinary_messages(self):
        self.chat.title = 'Test & <forum>'
        self.bot.me.return_value = SimpleNamespace(id=20, can_read_all_group_messages=False)
        self.bot.get_chat_member.return_value = SimpleNamespace(status='member')
        message = self.message(answer=AsyncMock())
        await self.module.save_topic(message, self.chat, 14, 41)
        message.answer.assert_awaited_once()
        reply = message.answer.await_args.args[0]
        self.assertIn('видит только часть сообщений', reply)
        self.assertIn('Найдите группу «Test &amp; &lt;forum&gt;» в списке чатов.', reply)
        self.assertIsNone(message.answer.await_args.kwargs.get('reply_markup'))
        self.module.trust_api.assert_not_called()

    def settings_callback(self):
        return SimpleNamespace(
            data=f'ttc:create:{self.chat.id}', bot=self.bot, from_user=self.actor,
            answer=AsyncMock(), message=SimpleNamespace(bot=self.bot, answer=AsyncMock()),
        )

    async def test_create_topic_preflight_requires_admin_with_topic_rights(self):
        self.bot.me.return_value = SimpleNamespace(id=20)
        self.bot.create_forum_topic = AsyncMock()
        for bot_member in (
            SimpleNamespace(status='member'),
            SimpleNamespace(status='administrator'),
            SimpleNamespace(status='administrator', can_manage_topics=False),
        ):
            with self.subTest(status=bot_member.status, can_manage_topics=getattr(bot_member, 'can_manage_topics', None)):
                self.bot.get_chat_member.side_effect = [SimpleNamespace(status='creator'), bot_member]
                callback = self.settings_callback()
                await self.module.trust_topic_setting(callback, SimpleNamespace(clear=AsyncMock()))
                callback.message.answer.assert_awaited_once()
                reply = callback.message.answer.await_args.args[0]
                self.assertIn('добавлен в форум', reply)
                self.assertIn('администратором форума', reply)
                self.assertIn('Управление темами', reply)
                self.assertIn('/trust_topic', reply)
                self.assertIn('Найдите группу «Test forum» в списке чатов.', reply)
                self.assertIsNone(callback.message.answer.await_args.kwargs.get('reply_markup'))
                self.bot.create_forum_topic.assert_not_awaited()
                self.module.trust_api.assert_not_called()

    async def test_create_topic_preflight_failures_explain_whether_creation_started(self):
        self.bot.me.return_value = SimpleNamespace(id=20)
        self.bot.create_forum_topic = AsyncMock()
        for error, expected in (
            (self.module.TelegramForbiddenError('bot was kicked'), 'добавлен в форум'),
            (self.module.TelegramAPIError('temporary failure'), 'Создание темы не началось'),
        ):
            with self.subTest(error=type(error).__name__):
                self.bot.get_chat_member.side_effect = [SimpleNamespace(status='creator'), error]
                callback = self.settings_callback()
                await self.module.trust_topic_setting(callback, SimpleNamespace(clear=AsyncMock()))
                callback.message.answer.assert_awaited_once()
                reply = callback.message.answer.await_args.args[0]
                self.assertIn(expected, reply)
                if isinstance(error, self.module.TelegramForbiddenError):
                    self.assertIn('Найдите группу «Test forum» в списке чатов.', reply)
                    self.assertIsNone(callback.message.answer.await_args.kwargs.get('reply_markup'))
                self.bot.create_forum_topic.assert_not_awaited()
                self.module.trust_api.assert_not_called()

    async def test_create_topic_permission_failure_explains_how_to_retry(self):
        self.bot.me.return_value = SimpleNamespace(id=20)
        self.bot.get_chat_member.side_effect = [
            SimpleNamespace(status='creator'),
            SimpleNamespace(status='administrator', can_manage_topics=True),
        ]
        self.bot.create_forum_topic = AsyncMock(side_effect=self.module.TelegramForbiddenError())
        callback = self.settings_callback()

        await self.module.trust_topic_setting(callback, SimpleNamespace(clear=AsyncMock()))

        callback.message.answer.assert_awaited_once()
        reply = callback.message.answer.await_args.args[0]
        self.assertIn('добавлен в форум', reply)
        self.assertIn('администратором форума', reply)
        self.assertIn('Управление темами', reply)
        self.assertIn('/trust_topic', reply)
        self.assertIn('Найдите группу «Test forum» в списке чатов.', reply)
        self.assertIsNone(callback.message.answer.await_args.kwargs.get('reply_markup'))
        self.bot.create_forum_topic.assert_awaited_once_with(self.chat.id, 'Доверие')
        self.module.trust_api.assert_not_called()

    async def test_create_topic_with_rights_configures_thread(self):
        self.bot.me.return_value = SimpleNamespace(id=20, can_read_all_group_messages=False)
        self.bot.get_chat_member.side_effect = [
            SimpleNamespace(status='creator'),
            SimpleNamespace(status='administrator', can_manage_topics=True),
            SimpleNamespace(status='creator'),
            SimpleNamespace(status='administrator'),
        ]
        self.bot.create_forum_topic = AsyncMock(return_value=SimpleNamespace(message_thread_id=41))
        self.module.trust_api.side_effect = None
        self.module.trust_api.return_value = {'thread_id': 41}
        callback = self.settings_callback()

        await self.module.trust_topic_setting(callback, SimpleNamespace(clear=AsyncMock()))

        self.bot.create_forum_topic.assert_awaited_once_with(self.chat.id, 'Доверие')
        self.module.trust_api.assert_awaited_once_with(
            'configure', chat_id=self.chat.id, owner_tg_id=self.actor.id, thread_id=41,
        )
        callback.message.answer.assert_awaited_once_with('Тема доверия включена.')

    async def test_unconfirmed_configuration_links_to_public_topic_without_retry(self):
        self.chat.username = 'publicforum'
        self.bot.me.return_value = SimpleNamespace(id=20, can_read_all_group_messages=True)
        self.module.trust_api.side_effect = None
        self.module.trust_api.return_value = None
        message = self.message(answer=AsyncMock())

        await self.module.save_topic(message, self.chat, 14, 41)

        message.answer.assert_awaited_once()
        self.assertEqual(message.answer.await_args.args[0], 'Не удалось подтвердить настройку. Откройте тему, скопируйте ссылку на сообщение и выберите «Ссылка на сообщение в теме» в /trust_topic.')
        topic_button = message.answer.await_args.kwargs['reply_markup'].inline_keyboard[0][0]
        self.assertEqual(topic_button.text, 'Открыть тему')
        self.assertEqual(topic_button.url, 'https://t.me/publicforum/41/41')
        self.module.trust_api.assert_awaited_once_with(
            'configure', chat_id=self.chat.id, owner_tg_id=14, thread_id=41,
        )

    async def test_forum_root_links_use_username_or_existing_private_invite(self):
        self.bot.me.return_value = SimpleNamespace(id=20)
        public_forum = SimpleNamespace(
            id=-10012345, type='supergroup', username='publicforum', is_forum=True,
            title='Public forum', invite_link='https://example.invalid/fake-public-invite',
        )
        private_forum = SimpleNamespace(
            id=-10012345, type='supergroup', username=None, is_forum=True,
            title='Private forum', invite_link='https://example.invalid/fake-private-invite',
        )
        for chat, expected_url in (
            (public_forum, 'https://t.me/publicforum'),
            (private_forum, 'https://example.invalid/fake-private-invite'),
        ):
            with self.subTest(chat=chat.title):
                self.bot.get_chat.return_value = chat
                self.bot.get_chat_member.side_effect = [
                    SimpleNamespace(status='creator'), SimpleNamespace(status='member'),
                ]
                callback = self.settings_callback()
                await self.module.trust_topic_setting(callback, SimpleNamespace(clear=AsyncMock()))
                callback.message.answer.assert_awaited_once()
                forum_button = callback.message.answer.await_args.kwargs['reply_markup'].inline_keyboard[0][0]
                self.assertEqual(forum_button.text, 'Открыть форум')
                self.assertEqual(forum_button.url, expected_url)

    async def test_create_topic_is_first_owner_action(self):
        self.bot.get_chat_member.return_value = SimpleNamespace(status='creator')
        message = SimpleNamespace(
            chat_shared=SimpleNamespace(chat_id=self.chat.id), bot=self.bot,
            from_user=self.actor, answer=AsyncMock(),
        )

        await self.module.trust_topic_selected(message)

        action_markup = message.answer.await_args_list[1].kwargs['reply_markup']
        self.assertEqual(
            [row[0].text for row in action_markup.inline_keyboard],
            ['Создать тему Доверие', 'Ссылка на сообщение в теме', 'Выключить карточки'],
        )

    async def test_ambiguous_create_error_warns_before_retry(self):
        self.bot.me.return_value = SimpleNamespace(id=20)
        self.bot.get_chat_member.side_effect = [
            SimpleNamespace(status='creator'),
            SimpleNamespace(status='administrator', can_manage_topics=True),
        ]
        self.bot.create_forum_topic = AsyncMock(side_effect=self.module.TelegramAPIError('network timeout'))
        callback = self.settings_callback()

        await self.module.trust_topic_setting(callback, SimpleNamespace(clear=AsyncMock()))

        callback.message.answer.assert_awaited_once()
        reply = callback.message.answer.await_args.args[0]
        self.assertIn('Проверьте темы форума', reply)
        self.assertIn('«Ссылка на сообщение в теме»', reply)
        self.assertIn('Повторяйте создание только если темы нет', reply)
        self.assertIn('Найдите группу «Test forum» в списке чатов.', reply)
        self.assertIsNone(callback.message.answer.await_args.kwargs.get('reply_markup'))
        self.bot.create_forum_topic.assert_awaited_once_with(self.chat.id, 'Доверие')
        self.module.trust_api.assert_not_called()

    async def test_duplicate_callback_does_not_repeat_alert_or_repaint_card(self):
        sent_card = SimpleNamespace(
            reply_markup=self.module.card_keyboard('https://t.me/trustbot?start=15', '15', 'https://t.me/c/12345/99', 11),
            edit_reply_markup=AsyncMock(),
        )
        callback = SimpleNamespace(
            id='123', from_user=self.actor, data='ttv:15', answer=AsyncMock(), message=sent_card,
        )
        first = {'message': 'Вы доверяете. Автор', 'count': 12}
        self.module.trust_api.side_effect = [first, {**first, 'duplicate': True}]
        await self.module.trust_topic_vote(callback)
        await self.module.trust_topic_vote(callback)
        callback.answer.assert_awaited_once_with('Вы доверяете. Автор', show_alert=True)
        sent_card.edit_reply_markup.assert_awaited_once()
        keyboard = sent_card.edit_reply_markup.await_args.kwargs['reply_markup'].inline_keyboard
        self.assertEqual(keyboard[1][0].text, 'Доверяю · 12')
