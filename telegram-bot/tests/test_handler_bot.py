import sys
import types
import unittest
from unittest import mock

try:
    from .bot_test_harness import (
        FakeBot,
        FakeCallback,
        FakeMessage,
        FakeState,
        import_fresh,
        install_dependency_stubs,
    )
except ImportError:
    from bot_test_harness import (
        FakeBot,
        FakeCallback,
        FakeMessage,
        FakeState,
        import_fresh,
        install_dependency_stubs,
    )


class PrivateEntryFeedbackTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        install_dependency_stubs(stub_common=False)
        self.handler_bot = import_fresh('handler_bot')

    async def test_message_to_bot_auth_failure_replies_with_api_error(self):
        message = FakeMessage(text='hello')

        with mock.patch.object(
            self.handler_bot.Misc,
            'post_tg_user',
            mock.AsyncMock(return_value=(500, {})),
        ):
            await self.handler_bot.message_to_bot(message, FakeState())

        self.assertEqual([reply.text for reply in message.replies], [self.handler_bot.Misc.MSG_ERROR_API])

    async def test_private_graph_and_map_commands_use_mini_app_buttons(self):
        graph_message = FakeMessage(text='/graph')
        await self.handler_bot.cmd_graph(graph_message, FakeState())
        graph_buttons = graph_message.replies[0].reply_markup.inline_keyboard
        self.assertTrue(all('web_app' in row[0].kwargs for row in graph_buttons))

        map_message = FakeMessage(text='/map')
        await self.handler_bot.cmd_map(map_message, FakeState())
        map_button = map_message.replies[0].reply_markup.inline_keyboard[0][0]
        self.assertIn('web_app', map_button.kwargs)
        offers_message = FakeMessage(text='/offers')
        await self.handler_bot.cmd_offers(offers_message, FakeState())
        offers_button = offers_message.replies[0].reply_markup.inline_keyboard[0][0]
        self.assertEqual(offers_message.replies[0].text, 'Карта предложений')
        self.assertIn('/offer/?service=on', offers_button.kwargs['web_app']['url'])

    def test_telegram_username_input_accepts_only_exact_public_profiles(self):
        allowed = {
            '@Pending_Name': 'pending_name',
            'https://t.me/Pending_Name': 'pending_name',
            'https://t.me/Pending_Name/': 'pending_name',
        }
        rejected = (
            '', 'pending_name', ' @pending_name', '@pending_name ',
            'hello @pending_name', '@pending_name @other_name',
            'http://t.me/pending_name', 'https://telegram.me/pending_name',
            'https://www.t.me/pending_name', 'https://evil.test/@t.me/pending_name',
            'https://user@t.me/pending_name', 'https://t.me:443/pending_name',
            'https://t.me/pending_name?start=1', 'https://t.me/pending_name?',
            'https://t.me/pending_name#post', 'https://t.me/pending_name#',
            'https://t.me/pending_name;param', 'https://t.me/pending_name/123',
            'https://t.me/c/123/456', 'https://t.me/s/pending_name',
            'https://t.me/joinchat', 'https://t.me/joinchat/',
            'https://t.me/joinchat/abcde', 'https://t.me/share',
            'https://t.me/share/', 'https://t.me/share/url',
            'https://t.me/+invite', 'https://t.me/pending_name//',
            'https://t.me/pending_name https://t.me/other_name',
            'look https://t.me/pending_name', 'https://[',
            '\x00https://t.me/pending_name', '\x1fhttps://t.me/pending_name',
        )

        for text, username in allowed.items():
            with self.subTest(text=text):
                self.assertEqual(self.handler_bot._telegram_username_input(text), username)
        for text in rejected:
            with self.subTest(text=text):
                self.assertEqual(self.handler_bot._telegram_username_input(text), '')

    async def test_exact_username_inputs_reuse_one_pending_profile_and_show_card(self):
        sender = {'user_id': 1, 'uuid': 'sender-uuid'}
        target = {'user_id': 2, 'uuid': 'target-uuid', 'pending_tg_username': 'pending_name'}

        with mock.patch.object(
            self.handler_bot.Misc,
            'post_tg_user',
            mock.AsyncMock(return_value=(200, sender)),
        ), mock.patch.object(
            self.handler_bot.Misc,
            'get_or_create_tg_username',
            mock.AsyncMock(return_value=(200, target)),
        ) as get_or_create, mock.patch.object(
            self.handler_bot.Misc,
            'show_card',
            mock.AsyncMock(),
        ) as show_card:
            for text in ('@Pending_Name', 'https://t.me/Pending_Name', 'https://t.me/Pending_Name/'):
                await self.handler_bot.message_to_bot(FakeMessage(text=text), FakeState())

        self.assertEqual(
            get_or_create.await_args_list,
            [mock.call('pending_name'), mock.call('pending_name'), mock.call('pending_name')],
        )
        self.assertEqual(show_card.await_count, 3)

    async def test_non_exact_forwarded_or_group_input_never_creates_pending_profile(self):
        sender = {'user_id': 1, 'uuid': 'sender-uuid'}
        cases = (
            ('hello @pending_name', False, self.handler_bot.ChatType.PRIVATE),
            ('@pending_name @other_name', False, self.handler_bot.ChatType.PRIVATE),
            ('look https://t.me/pending_name', False, self.handler_bot.ChatType.PRIVATE),
            ('https://t.me/pending_name https://t.me/other_name', False, self.handler_bot.ChatType.PRIVATE),
            (' @pending_name ', False, self.handler_bot.ChatType.PRIVATE),
            (' https://t.me/pending_name ', False, self.handler_bot.ChatType.PRIVATE),
            ('\x00https://t.me/pending_name', False, self.handler_bot.ChatType.PRIVATE),
            ('@pending_name', True, self.handler_bot.ChatType.PRIVATE),
            ('https://t.me/pending_name', False, self.handler_bot.ChatType.GROUP),
        )
        for text, forwarded, chat_type in cases:
            message = FakeMessage(text=text)
            message.chat.type = chat_type
            if forwarded:
                origin = self.handler_bot.MessageOriginUser()
                origin.sender_user = message.from_user
                message.forward_origin = origin
            with mock.patch.object(
                self.handler_bot.Misc,
                'post_tg_user',
                mock.AsyncMock(return_value=(200, sender)),
            ), mock.patch.object(
                self.handler_bot.Misc,
                'get_or_create_tg_username',
                mock.AsyncMock(),
            ) as get_or_create, mock.patch.object(
                self.handler_bot.Misc,
                'api_request',
                mock.AsyncMock(return_value=(200, [])),
            ), mock.patch.object(
                self.handler_bot.Misc,
                'text_search_phrase',
                return_value='',
            ):
                await self.handler_bot.message_to_bot(message, FakeState())
            get_or_create.assert_not_awaited()

    async def test_service_entry_preserves_legacy_offer_commands(self):
        sys.modules['aiogram.types'].InputMediaPhoto = types.SimpleNamespace
        sys.modules['aiogram.types'].InputMediaVideo = types.SimpleNamespace
        actual_service = import_fresh('handler_universal_offer').UniversalOffer
        service = types.SimpleNamespace(UniversalOffer=types.SimpleNamespace(
            start=mock.AsyncMock(), open=mock.AsyncMock(), enroll=mock.AsyncMock(),
            parse_link=actual_service.parse_link, parse_enrollment_link=actual_service.parse_enrollment_link,
            parse_personal_link=actual_service.parse_personal_link))
        legacy = types.SimpleNamespace(Offer=types.SimpleNamespace(cmd_offer=mock.AsyncMock()))
        with mock.patch.dict(sys.modules, handler_universal_offer=service, handler_offer=legacy):
            for command in ('/offer', '/offer@DoveraBot'):
                await self.handler_bot.cmd_offer(FakeMessage(command), FakeState())
            for command in ('/offer question', '/offer_multi'):
                await self.handler_bot.cmd_offer(FakeMessage(command), FakeState())
            self.assertEqual(service.UniversalOffer.start.await_count, 2)
            self.assertEqual(legacy.Offer.cmd_offer.await_count, 2)
            uid = '12345678-1234-1234-1234-123456789012'
            with mock.patch.object(self.handler_bot.Misc, 'post_tg_user', mock.AsyncMock(return_value=(200, {'uuid': 'actor'}))):
                offer_sid = 'AbCdEf1234'
                await self.handler_bot.cmd_start(FakeMessage('/start svc-' + offer_sid), FakeState())
                self.assertEqual(service.UniversalOffer.open.call_args.args[-1], offer_sid)
                self.assertEqual(service.UniversalOffer.open.call_args.kwargs, {})
                for payload in (uid, '', 'bad', 'A' * 21, 'A' * 23, 'A' * 21 + 'B', 'A' * 21 + '=', '-' * 36):
                    service.UniversalOffer.open.reset_mock()
                    message = FakeMessage('/start svc-' + payload)
                    await self.handler_bot.cmd_start(message, FakeState())
                    self.assertEqual(message.replies[-1].text, 'Некорректная ссылка на офер.')
                    service.UniversalOffer.open.assert_not_awaited()
                enrollment = actual_service.enrollment_link(offer_sid).split('svce-')[1]
                await self.handler_bot.cmd_start(FakeMessage('/start svce-' + enrollment), FakeState())
                service.UniversalOffer.enroll.assert_awaited_once()
                personal = actual_service.personal_link(offer_sid, 'friend0001').split('svcp-')[1]
                await self.handler_bot.cmd_start(FakeMessage('/start svcp-' + personal), FakeState())
                self.assertEqual(service.UniversalOffer.open.call_args.kwargs['recipient_sid'], 'friend0001')
        with mock.patch.object(self.handler_bot.Misc, 'get_template', mock.AsyncMock(return_value=(200, 'Start'))):
            message = FakeMessage('/start')
            await self.handler_bot.cmd_start(message, FakeState())
            buttons = [b for row in message.replies[-1].reply_markup.inline_keyboard for b in row]
            self.assertEqual([b.text for b in buttons], ['Соглашаюсь'])

    async def test_personal_commands_clear_old_input_and_open_own_lists(self):
        offer = types.SimpleNamespace(actor=mock.AsyncMock(return_value={'uuid': 'actor'}), listing=mock.AsyncMock())
        booking = types.SimpleNamespace(listing=mock.AsyncMock())
        with mock.patch.dict(sys.modules, handler_universal_offer=types.SimpleNamespace(UniversalOffer=offer),
                            handler_service_booking=types.SimpleNamespace(ServiceBooking=booking)):
            for command, token in (('myoffers', None), ('bookings', 'o:a:0:-'), ('requests', 'i:a:0:-')):
                for active in (False, True):
                    state = FakeState({'booking_id': 12})
                    message = FakeMessage('/' + command)
                    if active:
                        await self.handler_bot.is_it_command(message, state)
                    else:
                        await self.handler_bot.cmd_personal_list(message, state)
                    self.assertEqual(state.data, {})
                    if token:
                        self.assertEqual(booking.listing.call_args.args[-1], token)
                    else:
                        offer.listing.assert_awaited_with(message, {'uuid': 'actor'})

    async def test_cmd_start_deeplink_auth_failure_replies_with_api_error(self):
        message = FakeMessage(text='/start abcdefghij')

        with mock.patch.object(
            self.handler_bot.Misc,
            'post_tg_user',
            mock.AsyncMock(return_value=(500, {})),
        ):
            await self.handler_bot.cmd_start(message, FakeState())

        self.assertEqual([reply.text for reply in message.replies], [self.handler_bot.Misc.MSG_ERROR_API])

    async def test_setplace_command_and_deeplink_use_the_normal_prompt(self):
        common = sys.modules['common']
        common.bot = FakeBot()
        await self.handler_bot.cmd_setplace(FakeMessage(text='/setplace'), FakeState())

        with mock.patch.object(
            self.handler_bot.Misc,
            'post_tg_user',
            mock.AsyncMock(return_value=(200, {'uuid': 'user-uuid'})),
        ):
            await self.handler_bot.cmd_start(FakeMessage(text='/start setplace'), FakeState())

        self.assertEqual([item[1] for item in common.bot.sent_messages], [
            self.handler_bot.Misc.MSG_LOCATION,
            self.handler_bot.Misc.MSG_LOCATION,
        ])
        self.assertTrue(all(
            type(item[2]).__name__ == 'InlineKeyboardMarkupStub'
            for item in common.bot.sent_messages
        ))

    async def test_cmd_start_meet_deeplink_keeps_invite_context_until_rules_consent(self):
        message = FakeMessage(text='/start m-12345678901')
        state = FakeState()
        sender = {
            'uuid': 'sender-uuid',
            'is_active': True,
            'did_meet': False,
            'created': True,
        }
        inviter = {'uuid': 'inviter-uuid', 'username': 'invite0001'}

        with mock.patch.object(
            self.handler_bot.Misc,
            'post_tg_user',
            mock.AsyncMock(return_value=(200, sender)),
        ), mock.patch.object(
            self.handler_bot.MeetId,
            'profile_by_meetId',
            mock.AsyncMock(return_value=inviter),
        ), mock.patch.object(
            self.handler_bot,
            'show_start',
            mock.AsyncMock(),
        ) as show_start:
            await self.handler_bot.cmd_start(message, state)

        self.assertEqual(
            state.data,
            {'meet_id': '12345678901', 'meet_inviter_sid': 'invite0001'},
        )
        show_start.assert_awaited_once_with(message, state)

    async def test_cmd_start_meet_deeplink_existing_user_skips_rules(self):
        message = FakeMessage(text='/start m-12345678901')
        state = FakeState()
        sender = {
            'uuid': 'sender-uuid', 'is_active': True, 'did_meet': False,
            'first_name': 'Requester', 'username': 'requester',
        }
        inviter = {'uuid': 'inviter-uuid', 'username': 'invite0001'}
        fake_bot = self.handler_bot.bot = FakeBot()

        with mock.patch.object(
            self.handler_bot.Misc,
            'post_tg_user',
            mock.AsyncMock(return_value=(200, sender)),
        ), mock.patch.object(
            self.handler_bot.MeetId,
            'profile_by_meetId',
            mock.AsyncMock(return_value=inviter),
        ), mock.patch.object(
            self.handler_bot,
            'show_start',
            mock.AsyncMock(),
        ) as show_start:
            await self.handler_bot.cmd_start(message, state)

        show_start.assert_not_awaited()
        self.assertEqual(state.data, {})
        self.assertEqual(fake_bot.sent_messages[0][0], message.chat.id)
        self.assertIn('Добро пожаловать в игру знакомств!', fake_bot.sent_messages[0][1])

    async def test_rules_consent_resumes_saved_meet_invite(self):
        callback = FakeCallback('70~agree')
        callback.message.from_user.id = 9009
        callback.message.from_user.is_bot = True
        state = FakeState({'meet_id': '12345678901', 'meet_inviter_sid': 'invite0001'})
        sender = {
            'uuid': 'sender-uuid',
            'did_meet': False,
            'first_name': 'Requester',
            'username': 'requester',
        }
        inviter = {'uuid': 'inviter-uuid', 'username': 'invite0001'}
        fake_bot = self.handler_bot.bot = FakeBot()

        with mock.patch.object(
            self.handler_bot.Misc,
            'post_tg_user',
            mock.AsyncMock(return_value=(200, sender)),
        ), mock.patch.object(
            self.handler_bot.MeetId,
            'profile_by_meetId',
            mock.AsyncMock(return_value=inviter),
        ):
            await self.handler_bot.cbq_agree_to_rules(callback, state)

        self.assertTrue(state.cleared)
        self.assertEqual(len(fake_bot.sent_messages), 1)
        sent_chat_id, welcome_text, _, _ = fake_bot.sent_messages[0]
        self.assertEqual(sent_chat_id, callback.message.chat.id)
        self.assertNotEqual(sent_chat_id, callback.message.from_user.id)
        self.assertIn('Добро пожаловать в игру знакомств!', welcome_text)
        self.assertTrue(callback.answered)

    async def test_update_profile_updates_telegram_data_photo_and_shows_card(self):
        message = FakeMessage(text='/update_profile')
        message.from_user.first_name = 'New'
        message.from_user.last_name = 'Name'
        old_profile = {'uuid': 'user-uuid'}
        updated_profile = {'uuid': 'user-uuid', 'first_name': 'Name New'}

        with mock.patch.object(
            self.handler_bot.Misc,
            'post_tg_user',
            mock.AsyncMock(return_value=(200, old_profile)),
        ) as post_tg_user, mock.patch.object(
            self.handler_bot.Misc,
            'get_user_photo',
            mock.AsyncMock(return_value='base64-photo'),
        ), mock.patch.object(
            self.handler_bot.Misc,
            'put_user_properties',
            mock.AsyncMock(return_value=(200, updated_profile)),
        ) as put_user_properties, mock.patch.object(
            self.handler_bot.Misc,
            'show_card',
            mock.AsyncMock(),
        ) as show_card:
            await self.handler_bot.cmd_update_profile(message, FakeState())

        post_tg_user.assert_awaited_once_with(message.from_user)
        put_user_properties.assert_awaited_once_with(
            uuid='user-uuid',
            first_name='New',
            last_name='Name',
            photo='base64-photo',
        )
        show_card.assert_awaited_once_with(
            profile=updated_profile,
            profile_sender=updated_profile,
            tg_user_sender=message.from_user,
            use_mini_app=True,
        )

    async def test_update_profile_without_telegram_photo_preserves_existing_photo(self):
        message = FakeMessage(text='/update_profile')

        with mock.patch.object(
            self.handler_bot.Misc,
            'post_tg_user',
            mock.AsyncMock(return_value=(200, {'uuid': 'user-uuid'})),
        ), mock.patch.object(
            self.handler_bot.Misc,
            'get_user_photo',
            mock.AsyncMock(return_value=None),
        ), mock.patch.object(
            self.handler_bot.Misc,
            'put_user_properties',
            mock.AsyncMock(return_value=(500, {})),
        ) as put_user_properties, mock.patch.object(
            self.handler_bot.Misc,
            'show_card',
            mock.AsyncMock(),
        ) as show_card:
            await self.handler_bot.cmd_update_profile(message, FakeState())

        put_user_properties.assert_awaited_once_with(
            uuid='user-uuid',
            first_name='Requester',
            last_name='',
        )
        show_card.assert_not_awaited()
        self.assertEqual(
            [reply.text for reply in message.replies],
            [self.handler_bot.Misc.MSG_ERROR_API],
        )

    async def test_forwarded_friend_target_auth_failure_replies_with_api_error(self):
        message = FakeMessage(text='forwarded hello')
        origin = self.handler_bot.MessageOriginUser()
        origin.sender_user = mock.Mock(
            id=2002,
            username='friend',
            first_name='Friend',
            last_name='User',
            is_bot=False,
        )
        message.forward_origin = origin

        with mock.patch.object(
            self.handler_bot.Misc,
            'post_tg_user',
            mock.AsyncMock(side_effect=[
                (200, {'uuid': 'requester-uuid', 'first_name': 'Requester'}),
                (500, {}),
            ]),
        ) as post_tg_user, mock.patch.object(
            self.handler_bot.Misc,
            'show_card',
            mock.AsyncMock(),
        ) as show_card:
            await self.handler_bot.message_to_bot(message, FakeState())

        self.assertEqual(post_tg_user.await_count, 2)
        self.assertEqual(post_tg_user.await_args_list[1].kwargs, {'did_bot_start': False})
        show_card.assert_not_awaited()
        self.assertEqual([reply.text for reply in message.replies], [self.handler_bot.Misc.MSG_ERROR_API])

    async def test_visible_bot_and_channel_forwards_use_authoritative_subject_paths(self):
        sender = {'uuid': 'requester-uuid', 'first_name': 'Requester'}
        targets = (
            (self.handler_bot.MessageOriginUser, 'sender_user', mock.Mock(
                id=2002, username='helper_bot', first_name='Helper', last_name='', is_bot=True,
            ), 'post_tg_user'),
            (self.handler_bot.MessageOriginChannel, 'chat', mock.Mock(
                id=-1002003, username='news', title='News', type='channel',
            ), 'post_tg_chat'),
        )
        for origin_type, attribute, forwarded, expected_method in targets:
            message = FakeMessage(text='forwarded')
            origin = origin_type()
            setattr(origin, attribute, forwarded)
            message.forward_origin = origin
            target = {'uuid': 'target-uuid', 'first_name': 'Target'}
            with mock.patch.object(
                self.handler_bot.Misc, 'post_tg_user',
                mock.AsyncMock(return_value=(200, sender)),
            ) as post_user, mock.patch.object(
                self.handler_bot.Misc, 'post_tg_chat',
                mock.AsyncMock(return_value=(200, target)),
            ) as post_chat, mock.patch.object(
                self.handler_bot.Misc, 'show_card', mock.AsyncMock(),
            ) as show_card:
                if expected_method == 'post_tg_user':
                    post_user.side_effect = [(200, sender), (200, target)]
                await self.handler_bot.message_to_bot(message, FakeState())

            if expected_method == 'post_tg_chat':
                post_chat.assert_awaited_once_with(forwarded)
            else:
                self.assertEqual(post_user.await_count, 2)
                self.assertEqual(post_user.await_args_list[1].kwargs, {'did_bot_start': False})
            show_card.assert_awaited_once()

    async def test_agree_to_rules_auth_failure_shows_alert_and_keeps_state(self):
        callback = FakeCallback('70~agree')
        state = FakeState()

        with mock.patch.object(
            self.handler_bot.Misc,
            'post_tg_user',
            mock.AsyncMock(return_value=(500, {})),
        ), mock.patch.object(
            self.handler_bot.Misc,
            'show_card',
            mock.AsyncMock(),
        ) as show_card:
            await self.handler_bot.cbq_agree_to_rules(callback, state)

        show_card.assert_not_awaited()
        self.assertFalse(state.cleared)
        self.assertTrue(callback.answered)
        self.assertTrue(callback.answer_show_alert)
        self.assertEqual(callback.answer_text, self.handler_bot.Misc.MSG_ERROR_API)

    async def test_agree_to_rules_success_shows_card_and_clears_state(self):
        callback = FakeCallback('70~agree')
        state = FakeState()
        profile = {'uuid': 'user-uuid', 'first_name': 'Friend'}

        with mock.patch.object(
            self.handler_bot.Misc,
            'post_tg_user',
            mock.AsyncMock(return_value=(200, profile)),
        ), mock.patch.object(
            self.handler_bot.Misc,
            'show_card',
            mock.AsyncMock(),
        ) as show_card:
            await self.handler_bot.cbq_agree_to_rules(callback, state)

        show_card.assert_awaited_once_with(
            profile=profile,
            profile_sender=profile,
            tg_user_sender=callback.from_user,
            use_mini_app=True,
        )
        self.assertTrue(state.cleared)
        self.assertTrue(callback.answered)
        self.assertFalse(callback.answer_show_alert)
        self.assertIsNone(callback.answer_text)


class _CaptureFilter:
    def __init__(self, path='F'):
        self.path = path

    def __getattr__(self, name):
        return _CaptureFilter('%s.%s' % (self.path, name))

    def __call__(self, *args, **kwargs):
        return ('filter_call', self.path, args, kwargs)

    def in_(self, values):
        return ('filter_in', self.path, values)

    def regexp(self, pattern):
        return ('filter_regexp', self.path, pattern)


class _CaptureRouter:
    def __init__(self):
        self.messages = []

    def message(self, *filters, **_kwargs):
        def register(handler):
            self.messages.append((filters, handler))
            return handler
        return register

    def callback_query(self, *_filters, **_kwargs):
        return lambda handler: handler


class LocationRouteTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        install_dependency_stubs(stub_common=False)
        aiogram = sys.modules['aiogram']
        aiogram.F = _CaptureFilter()
        self.router = _CaptureRouter()
        aiogram.Router = lambda: self.router
        filters = sys.modules['aiogram.filters']
        filters.StateFilter = lambda state: ('state', state)
        filters.Command = lambda *args, **kwargs: ('command', args, kwargs)
        filters.CommandStart = lambda *args, **kwargs: ('command_start', args, kwargs)
        self.handler_bot = import_fresh('handler_bot')

    def routed_location_handler(self, message, state):
        for filters, handler in self.router.messages:
            if handler.__name__ != 'process_location_input':
                continue
            for item in filters:
                if isinstance(item, tuple) and item[:1] == ('state',) and state.state is not item[1]:
                    return None
                if isinstance(item, tuple) and item[:1] == ('filter_in',) and (
                    item[1] == 'F.chat.type' and message.chat.type not in item[2]
                ):
                    return None
            return handler
        self.fail('location handler was not registered')

    async def test_router_accepts_native_pin_and_typed_coordinates(self):
        for message in (
            FakeMessage(content_type='location'),
            FakeMessage(text='55.75, 37.62'),
        ):
            if message.content_type == 'location':
                message.location = types.SimpleNamespace(latitude=55.75, longitude=37.62)
            state = FakeState()
            state.state = self.handler_bot.FSMgeo.geo
            with mock.patch.object(
                self.handler_bot.Misc, 'post_tg_user',
                mock.AsyncMock(return_value=(200, {'uuid': 'user-uuid'})),
            ), mock.patch.object(
                self.handler_bot.Misc, 'put_user_properties',
                mock.AsyncMock(return_value=(200, {'uuid': 'user-uuid'})),
            ) as save, mock.patch.object(self.handler_bot.Misc, 'show_card', mock.AsyncMock()):
                handler = self.routed_location_handler(message, state)
                self.assertIsNotNone(handler)
                await handler(message, state)
            save.assert_awaited_once_with(uuid='user-uuid', latitude=55.75, longitude=37.62)
            self.assertTrue(state.cleared)

    async def test_invalid_native_pin_keeps_state_and_never_calls_profile_api(self):
        for latitude, longitude in (
            (float('nan'), 37.62), (91, 37.62),
            (55.75, float('inf')), (55.75, 181),
        ):
            message = FakeMessage(content_type='location')
            message.location = types.SimpleNamespace(latitude=latitude, longitude=longitude)
            state = FakeState()
            state.state = self.handler_bot.FSMgeo.geo
            with mock.patch.object(self.handler_bot.Misc, 'post_tg_user', mock.AsyncMock()) as post, mock.patch.object(
                self.handler_bot.Misc, 'put_user_properties', mock.AsyncMock(),
            ) as save:
                await self.routed_location_handler(message, state)(message, state)
            post.assert_not_awaited()
            save.assert_not_awaited()
            self.assertFalse(state.cleared)
            self.assertEqual(type(message.replies[-1].reply_markup).__name__, 'InlineKeyboardMarkupStub')

    async def test_command_interrupt_clears_location_state_without_profile_write(self):
        message = FakeMessage(text='/start')
        state = FakeState()
        state.state = self.handler_bot.FSMgeo.geo
        command = mock.AsyncMock()
        with mock.patch.dict(self.handler_bot.commands_dict, {'start': command}), mock.patch.object(
            self.handler_bot.Misc, 'put_user_properties', mock.AsyncMock(),
        ) as save:
            await self.routed_location_handler(message, state)(message, state)

        command.assert_awaited_once_with(message, state)
        save.assert_not_awaited()
        self.assertTrue(state.cleared)

    async def test_unknown_command_preserves_active_state_data(self):
        message = FakeMessage(text='/what@doverabot')
        state = FakeState({'what': 'query_person'})
        state.state = self.handler_bot.FSMgeo.geo

        self.assertTrue(await self.handler_bot.is_it_command(message, state))
        self.assertFalse(state.cleared)
        self.assertEqual(state.data, {'what': 'query_person'})
        self.assertIn('Неизвестная команда', message.replies[0].text)

    async def test_cancel_clears_state_without_dispatch(self):
        message = FakeMessage(text='/cancel@doverabot')
        state = FakeState({'what': 'query_person'})
        state.state = self.handler_bot.FSMgeo.geo
        command = mock.AsyncMock()

        with mock.patch.dict(self.handler_bot.commands_dict, {'start': command}):
            self.assertTrue(await self.handler_bot.is_it_command(message, state))

        command.assert_not_awaited()
        self.assertTrue(state.cleared)
        self.assertEqual(message.replies[0].text, self.handler_bot.Misc.MSG_YOU_CANCELLED_INPUT)

    async def test_qualified_command_dispatches_after_clearing_state(self):
        message = FakeMessage(text='/start@doverabot')
        state = FakeState({'what': 'query_person'})
        state.state = self.handler_bot.FSMgeo.geo
        command = mock.AsyncMock()

        with mock.patch.dict(self.handler_bot.commands_dict, {'start': command}):
            self.assertTrue(await self.handler_bot.is_it_command(message, state))

        command.assert_awaited_once_with(message, state)
        self.assertTrue(state.cleared)

    async def test_offer_route_is_exact(self):
        filters = next(filters for filters, handler in self.router.messages if handler.__name__ == 'cmd_offer')
        pattern = next(item[1][0] for item in filters if isinstance(item, tuple) and item[0] == 'command')
        self.assertIsNone(pattern.search('offers_map'))
        self.assertIsNotNone(pattern.search('offer'))
        self.assertIsNotNone(pattern.search('offer_multi'))

    def test_video_vote_command_and_link_dispatch_remain_idle_only(self):
        routes = {handler.__name__: filters for filters, handler in self.router.messages}
        self.assertIn(("command", ("videovote",), {}), routes["cmd_video_vote"])
        self.assertIn(("state", None), routes["cmd_video_vote"])
        self.assertIn(("state", None), routes["message_to_bot"])
        self.assertNotIn("video_vote_youtube_source", routes)

    async def test_global_interrupt_is_registered_before_state_handlers(self):
        names = [handler.__name__ for _, handler in self.router.messages]
        self.assertLess(names.index('cmd_personal_list'), names.index('message_to_bot'))
        interrupt_index = names.index('interrupt_command')
        location_index = names.index('process_location_input')
        filters = self.router.messages[interrupt_index][0]

        self.assertLess(interrupt_index, location_index)
        self.assertTrue(any(getattr(item, 'path', None) == 'F.text' for item in filters))
        self.assertIn(('state', '*'), filters)
        self.assertTrue(any(
            item[:2] == ('filter_regexp', 'F.text') and item[2] == r'^/'
            for item in filters if isinstance(item, tuple)
        ))
        self.assertTrue(any(
            item[:2] == ('filter_in', 'F.chat.type') and 'private' in item[2]
            for item in filters if isinstance(item, tuple)
        ))

    async def test_global_interrupt_handles_each_fsm_family_without_state_work(self):
        active_states = (
            self.handler_bot.FSMagreeToRules.ask,  # onboarding
            self.handler_bot.FSMquery.ask,         # search
            self.handler_bot.FSMgeo.geo,           # media/location
            object(),                              # relationship router state
            object(),                              # rental router state
        )
        command = mock.AsyncMock()
        with mock.patch.dict(self.handler_bot.commands_dict, {'start': command}):
            for active_state in active_states:
                with self.subTest(active_state=active_state):
                    message = FakeMessage(text='/start@doverabot')
                    state = FakeState({'payload': 'untouched'})
                    state.state = active_state
                    await self.handler_bot.interrupt_command(message, state)
                    self.assertTrue(state.cleared)
                    self.assertEqual(state.data, {})
        self.assertEqual(command.await_count, len(active_states))

    async def test_meet_location_save_returns_to_preview_without_profile_card(self):
        handler_callbacks = import_fresh('handler_callbacks')
        message = FakeMessage(content_type='location')
        message.location = types.SimpleNamespace(latitude=55.75, longitude=37.62)
        state = FakeState({
            'uuid': 'user-uuid',
            'meet_location_preview': True,
            'tg_user_sender_id': message.from_user.id,
        })
        state.state = self.handler_bot.FSMgeo.geo
        profile = {'uuid': 'user-uuid', 'latitude': 55.75, 'longitude': 37.62}

        with mock.patch.object(
            self.handler_bot.Misc, 'post_tg_user',
            mock.AsyncMock(return_value=(200, {'uuid': 'user-uuid'})),
        ), mock.patch.object(
            self.handler_bot.Misc, 'put_user_properties',
            mock.AsyncMock(return_value=(200, profile)),
        ) as save, mock.patch.object(
            handler_callbacks, 'meet_show_preview', mock.AsyncMock(),
        ) as preview:
            await self.routed_location_handler(message, state)(message, state)

        save.assert_awaited_once_with(uuid='user-uuid', latitude=55.75, longitude=37.62)
        preview.assert_awaited_once_with(state, profile)
        self.assertFalse(state.cleared)


if __name__ == '__main__':
    unittest.main()
