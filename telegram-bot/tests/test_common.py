import asyncio
import types
import unittest
from unittest import mock

from bot_test_harness import (
    FakeCallback,
    FakeBot,
    import_fresh,
    install_dependency_stubs,
)


class CommonRuntimeDeeplinkTests(unittest.TestCase):
    def setUp(self):
        install_dependency_stubs(stub_common=False)
        self.common = import_fresh('common')

    def test_start_deeplink_uses_runtime_username_and_preserves_payload(self):
        self.assertEqual(
            self.common.Misc.get_start_deeplink('meet'),
            't.me/DoveraBot?start=meet',
        )
        self.assertEqual(
            self.common.Misc.get_start_deeplink('m-meet-token', https=True),
            'https://t.me/DoveraBot?start=m-meet-token',
        )
        self.assertEqual(
            self.common.Misc.get_deeplink({'username': 'woman'}),
            't.me/DoveraBot?start=woman',
        )

    def test_private_mini_app_launcher_and_login_url_fallback_are_explicit(self):
        mini = self.common.Misc.make_launch_button(
            'Схема', 'https://graph.example/?user_trusts=alice', use_mini_app=True,
            keep_user_data='on',
        )
        self.assertNotIn('login_url', mini.kwargs)
        self.assertEqual(
            mini.kwargs['web_app']['url'],
            'https://graph.example/?user_trusts=alice&mini_app=1&v=%s' % self.common.CACHE_BURST_TOKEN,
        )
        fallback = self.common.Misc.make_launch_button(
            'Схема', 'https://graph.example/?user_trusts=alice', use_mini_app=False,
            keep_user_data='on',
        )
        self.assertNotIn('web_app', fallback.kwargs)
        self.assertIn('login_url', fallback.kwargs)

    def test_schema_rod_map_launchers_are_mini_app_first(self):
        for label, path in (
            ('Сфера доверия', 'https://graph.example/?user_trusts=alice'),
            ('Род', 'https://graph.example/?user_genesis_tree=alice'),
            ('Карта', 'https://map.example/?uuid_trustees=alice'),
        ):
            with self.subTest(label=label):
                button = self.common.Misc.make_launch_button(label, path)
                self.assertIn('web_app', button.kwargs)
                self.assertNotIn('login_url', button.kwargs)

    def test_profile_location_prompt_uses_inline_cancel_without_reply_keyboard(self):
        bot = FakeBot()
        self.common.bot = bot
        state = types.SimpleNamespace(
            set_state=mock.AsyncMock(),
            update_data=mock.AsyncMock(),
        )
        message = types.SimpleNamespace(chat=types.SimpleNamespace(id=7))

        asyncio.run(self.common.Misc.prompt_location(message, state))

        self.assertEqual(bot.sent_messages[0][1], self.common.Misc.MSG_LOCATION)
        self.assertEqual(type(bot.sent_messages[0][2]).__name__, 'InlineKeyboardMarkupStub')
        self.assertFalse(hasattr(bot.sent_messages[0][2], 'keyboard'))
        self.assertEqual(bot.sent_messages[0][2].inline_keyboard[0][0].text, 'Отмена')

    def test_main_mini_app_group_routes_are_whitelisted_and_compact(self):
        self.assertEqual(
            self.common.Misc.make_main_mini_app_url('map', chat_id=-100123),
            'https://t.me/DoveraBot?startapp=m_-100123',
        )
        self.assertEqual(
            self.common.Misc.make_main_mini_app_url('graph', chat_id=-100123),
            'https://t.me/DoveraBot?startapp=g_-100123',
        )
        self.assertIsNone(self.common.Misc.make_main_mini_app_url('redirect', chat_id=-100123))
        self.assertIsNone(self.common.Misc.make_main_mini_app_url('map', chat_id='https://evil.example'))
        self.assertIsNone(self.common.Misc.make_main_mini_app_url('map', chat_id=-100123, redirect='x'))

    def test_group_and_channel_pin_buttons(self):
        expected_card = (
            'Мир — вашему дому!\n\n'
            '1. Нажмите «Карта» и установите свою точку. Смотрите точки и доверия других участников. '
            'Отмечайте, кому доверяете и с кем желаете и не желаете встретиться.\n\n'
            '2. Нажмите «Куда пойти». Отметьте желаемые и нежелаемые места. Нажмите «Пойти» — и получите '
            'приглашение в лучшую компанию в любимом месте. Кто ещё придёт — сюрприз!\n\n'
            '3. Перейдите в «Знакомства» и нажмите «Вход». Отмечайте, кто вам нравится. Игра подберёт вам пару '
            'из взаимных симпатий. С кем встретитесь — сюрприз!\n\n'
            'Доброго пути!'
        )
        card, card_markup = self.common.Misc.group_map_card(-100123)
        self.assertEqual(card, expected_card)
        self.assertEqual(card_markup.inline_keyboard[0][0].text, 'Карта')
        self.assertRegex(card_markup.inline_keyboard[0][0].url, r'\?startapp=p_-100123_[0-9a-f]{32}$')
        for chat_type in ('group', 'supergroup', 'channel'):
            chat = types.SimpleNamespace(id=-100123, title='Тест', username='test_group', type=chat_type)
            with mock.patch.object(self.common.Misc, 'chat_pin_message_text', mock.AsyncMock(return_value='pin')):
                text, markup = asyncio.run(self.common.Misc.make_pin_group_message(
                    chat, group_id=chat.id if chat_type != 'channel' else None,
                ))
            buttons = markup.inline_keyboard[0]
            if chat_type == 'channel':
                self.assertEqual(text, 'pin')
                self.assertEqual([b.text for b in buttons], ['Карта', 'Схема'])
                self.assertEqual(buttons[1].url, 'https://t.me/DoveraBot?startapp=g_-100123')
            else:
                self.assertEqual(text, expected_card)
                self.assertEqual([b.text for b in buttons], ['Карта'])
                self.assertRegex(buttons[0].url, r'\?startapp=p_-100123_[0-9a-f]{32}$')
            if chat_type == 'channel':
                self.assertEqual(buttons[0].url, 'https://t.me/DoveraBot?startapp=m_-100123')

    def test_sent_message_survives_storage_failure_and_send_failure_is_logged(self):
        chat = types.SimpleNamespace(id=-100123, title='Тест', username='', type='group')
        sent = types.SimpleNamespace(message_id=42)
        send_message = mock.AsyncMock(return_value=sent)
        with mock.patch.object(self.common.Misc, 'make_pin_group_message', mock.AsyncMock(return_value=('pin', None))), \
             mock.patch.object(self.common, 'bot', types.SimpleNamespace(send_message=send_message)), \
             mock.patch.object(self.common.TgGroup, 'put', mock.AsyncMock(side_effect=RuntimeError('store failed'))), \
             self.assertLogs(level='ERROR') as logs:
            self.assertIs(asyncio.run(self.common.Misc.send_pin_group_message(chat)), sent)
        send_message.assert_awaited_once_with(chat_id=chat.id, text='pin', reply_markup=None, disable_notification=True)
        self.assertIn('store failed', logs.output[0])
        with mock.patch.object(self.common.Misc, 'make_pin_group_message', mock.AsyncMock(return_value=('pin', None))), \
             mock.patch.object(self.common, 'bot', types.SimpleNamespace(send_message=mock.AsyncMock(side_effect=self.common.TelegramNetworkError('send failed')))), \
             self.assertLogs(level='ERROR') as logs:
            self.assertIsNone(asyncio.run(self.common.Misc.send_pin_group_message(chat)))
        self.assertIn('send failed', logs.output[0])

    def test_post_tg_user_keeps_created_after_successful_photo_update(self):
        user = types.SimpleNamespace(
            id=1001, last_name='', first_name='Requester', username='requester', is_bot=False,
        )
        with mock.patch.object(
            self.common.Misc,
            'api_request',
            mock.AsyncMock(return_value=(200, {'uuid': 'user-uuid', 'created': True})),
        ), mock.patch.object(
            self.common.Misc,
            'update_user_photo',
            mock.AsyncMock(return_value=(200, {'uuid': 'user-uuid'})),
        ):
            status, profile = asyncio.run(self.common.Misc.post_tg_user(user))

        self.assertEqual(status, 200)
        self.assertTrue(profile['created'])


class MeetPreviewMarkupTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        install_dependency_stubs(stub_common=False)
        self.common = import_fresh('common')
        self.common.bot = FakeBot()

    async def test_meet_preview_has_exactly_publish_edit_and_cancel_actions(self):
        profile = {
            'uuid': 'profile-uuid',
            'first_name': 'Person',
            'dob': '2000-01-01',
            'photo': 'photo-url',
        }
        with mock.patch.object(
            self.common.Misc,
            'count_meet_invited',
            mock.AsyncMock(return_value={'invited': 0, 'sympa_to': 0, 'sympa_from': 0}),
        ), mock.patch.object(
            self.common.Misc,
            'get_photo_buffered',
            mock.AsyncMock(return_value='photo'),
        ):
            await self.common.Misc.show_edit_meet(
                1001,
                profile,
                preview=True,
            )

        markup = self.common.bot.sent_photos[0][3]
        self.assertEqual(
            [button.text for row in markup.inline_keyboard for button in row],
            ['Опубликовать и участвовать', 'Изменить', 'Отмена'],
        )

    async def test_meet_edit_has_the_existing_profile_location_action(self):
        profile = {
            'uuid': 'profile-uuid',
            'username': 'profilesid',
            'first_name': 'Person',
            'dob': '2000-01-01',
            'photo': 'photo-url',
        }
        with mock.patch.object(
            self.common.Misc,
            'count_meet_invited',
            mock.AsyncMock(return_value={'invited': 0, 'sympa_to': 0, 'sympa_from': 0}),
        ), mock.patch.object(
            self.common.Misc,
            'get_photo_buffered',
            mock.AsyncMock(return_value='photo'),
        ):
            await self.common.Misc.show_edit_meet(1001, profile, edit=True)

        markup = self.common.bot.sent_photos[0][3]
        location = next(
            button for row in markup.inline_keyboard for button in row
            if button.text == 'Место на карте'
        )
        self.assertEqual(
            location.callback_data,
            f'{self.common.KeyboardType.LOCATION}{self.common.KeyboardType.SEP}profile-uuid'
            f'{self.common.KeyboardType.SEP}'
            f'{self.common.KeyboardType.SEP}{self.common.Misc.CARD_TYPE_MEET}{self.common.KeyboardType.SEP}',
        )

    async def test_meet_launcher_labels_and_versioned_urls(self):
        profile = {
            'uuid': 'profile-uuid',
            'username': 'profilesid',
            'first_name': 'Person',
            'dob': '2000-01-01',
            'photo': 'photo-url',
        }
        with mock.patch.object(
            self.common.Misc,
            'count_meet_invited',
            mock.AsyncMock(return_value={'invited': 0, 'sympa_to': 0, 'sympa_from': 0}),
        ), mock.patch.object(
            self.common.Misc,
            'get_photo_buffered',
            mock.AsyncMock(return_value='photo'),
        ):
            await self.common.Misc.show_edit_meet(1001, profile)

        buttons = [button for row in self.common.bot.sent_photos[0][3].inline_keyboard for button in row]
        launchers = {button.text: button.kwargs['web_app']['url'] for button in buttons if 'web_app' in button.kwargs}
        self.assertEqual(
            launchers,
            {
                'Карта знакомств': 'https://doverabot.ru?mini_app=1&v=%s' % self.common.CACHE_BURST_TOKEN,
                'Доверие участников': 'https://mgraph.doverabot.ru?mini_app=1&v=%s' % self.common.CACHE_BURST_TOKEN,
            },
        )


class PendingProfileCardTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        install_dependency_stubs(stub_common=False)
        self.common = import_fresh('common')

    async def test_pending_card_is_labelled_and_has_no_message_actions(self):
        sender = {
            'user_id': 1, 'uuid': 'sender-uuid', 'did_meet': None,
            'r_sympa_username': None,
        }
        pending = {
            'user_id': 2, 'uuid': 'target-uuid', 'username': 'targetsid1',
            'first_name': '@pending_name', 'comment': '', 'is_org': True,
            'subject_kind': 'unknown', 'is_person': False,
            'gender': None, 'trust_count': 0, 'sum_thanks_count': 0,
            'acq_count': 0, 'mistrust_count': 0, 'invite_meet_count': 0,
            'did_meet': None, 'owner': {}, 'tg_data': [], 'keys': [],
            'pending_tg_username': 'pending_name', 'is_active': False,
            'is_power': False, 'latitude': None, 'longitude': None,
        }
        tg_user = types.SimpleNamespace(id=1001)
        self.common.bot_data.id = 9999

        with mock.patch.object(
            self.common.Misc,
            'call_response_relations',
            mock.AsyncMock(return_value=(200, {
                'from_to': {'attitude': self.common.Attitude.TRUST, 'is_sympa_confirmed': False},
                'to_from': {'attitude': None, 'is_sympa_confirmed': False},
            })),
        ), mock.patch.object(
            self.common.Misc,
            'send_or_edit_card',
            mock.AsyncMock(),
        ) as send_card:
            await self.common.Misc.show_card(
                pending, sender, tg_user, message_to_forward_id='forwarded-message',
            )

        reply, markup = send_card.await_args.args[:2]
        labels = [button.text for row in markup.inline_keyboard for button in row]
        schema_button = next(button for row in markup.inline_keyboard for button in row if button.text == 'Сфера доверия')
        self.assertEqual(
            schema_button.kwargs['web_app']['url'],
            'https://d3.doverabot.ru/?user_trusts=targetsid1&viewer_uuid=sender-uuid&mini_app=1&v=%s' % self.common.CACHE_BURST_TOKEN,
        )
        self.assertIn('Неподтверждённое имя Telegram: @pending_name', reply)
        self.assertNotIn('Написать', labels)
        self.assertNotIn('Архив', labels)
        self.assertNotIn('Знакомы', labels)
        self.assertTrue(all(button is not None for row in markup.inline_keyboard for button in row))

        pending.update(
            pending_tg_username=None,
            subject_kind='bot',
            is_person=False,
            tg_data=[{'tg_uid': '2', 'tg_username': 'helper_bot'}],
        )
        with mock.patch.object(
            self.common.Misc,
            'call_response_relations',
            mock.AsyncMock(return_value=(200, {
                'from_to': {'attitude': None, 'is_sympa_confirmed': False},
                'to_from': {'attitude': None, 'is_sympa_confirmed': False},
            })),
        ), mock.patch.object(self.common.Misc, 'send_or_edit_card', send_card):
            await self.common.Misc.show_card(pending, sender, tg_user)
        markup = send_card.await_args.args[1]
        labels = [button.text for row in markup.inline_keyboard for button in row]
        self.assertNotIn('Написать', labels)
        self.assertNotIn('Архив', labels)
        self.assertNotIn('Знакомы', labels)

class CommonCallbackParserTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        install_dependency_stubs(stub_common=False)
        self.common = import_fresh('common')

    async def test_callback_parts_and_notice(self):
        callback = FakeCallback('44~offer-uuid~2~referrer')

        self.assertEqual(
            self.common.Misc.parse_callback_data(
                callback,
                self.common.KeyboardType.OFFER_ANSWER,
                min_parts=3,
            ),
            ['44', 'offer-uuid', '2', 'referrer'],
        )
        self.assertEqual(self.common.Misc.callback_int_part(callback, 2), 2)

        await self.common.Misc.answer_callback_notice(callback)

        self.assertTrue(callback.answered)
        self.assertTrue(callback.answer_show_alert)
        self.assertIn('кнопка устарела', callback.answer_text.lower())

    def test_get_sid_from_callback_validates_payload(self):
        valid = FakeCallback('65~abcdefghij~targetuser1~123')
        invalid = FakeCallback('65~not-valid~targetuser1~123')

        self.assertEqual(self.common.Misc.get_sid_from_callback(valid), 'abcdefghij')
        self.assertIsNone(self.common.Misc.get_sid_from_callback(invalid))

class LegacyMediaPackTests(unittest.TestCase):
    def setUp(self):
        install_dependency_stubs(stub_common=False)
        self.common = import_fresh('common')

    def test_tgdesc_uses_largest_photo_from_media_pack(self):
        message = types.SimpleNamespace(
            message_id=11,
            chat=types.SimpleNamespace(id=22),
            media_group_id='pack-1',
            caption='caption',
            photo=[
                types.SimpleNamespace(file_id='small-photo'),
                types.SimpleNamespace(file_id='large-photo'),
            ],
            audio=None,
            video=None,
            document=None,
            voice=None,
        )

        desc = self.common.TgDesc.from_message(message, 'uuid-pack')

        self.assertEqual(desc['message_id'], 11)
        self.assertEqual(desc['chat_id'], 22)
        self.assertEqual(desc['media_group_id'], 'pack-1')
        self.assertEqual(desc['caption'], 'caption')
        self.assertEqual(desc['file_type'], 'photo')
        self.assertEqual(desc['file_id'], 'large-photo')
        self.assertEqual(desc['uuid_pack'], 'uuid-pack')

    def test_tgdesc_records_voice_file_when_no_photo(self):
        message = types.SimpleNamespace(
            message_id=12,
            chat=types.SimpleNamespace(id=23),
            media_group_id='',
            caption='',
            photo=None,
            audio=None,
            video=None,
            document=None,
            voice=types.SimpleNamespace(file_id='voice-file'),
        )

        desc = self.common.TgDesc.from_message(message, 'uuid-pack')

        self.assertEqual(desc['file_type'], 'voice')
        self.assertEqual(desc['file_id'], 'voice-file')

if __name__ == '__main__':
    unittest.main()
