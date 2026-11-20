import copy
import html
from io import BytesIO
import sys
import types
import unittest
from uuid import uuid4
from unittest import mock

from bot_test_harness import FakeMessage, FakeState, FakeCallback, install_dependency_stubs, import_fresh


class UniversalOfferTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        install_dependency_stubs()
        sys.modules['common'].OperationType.NULLIFY_ATTITUDE = 4
        sys.modules['common'].Misc.LOCATION_INPUT_INSTRUCTION = 'shared location input instruction'
        sys.modules['aiogram.types'].InputMediaPhoto = types.SimpleNamespace
        sys.modules['aiogram.types'].InputMediaVideo = types.SimpleNamespace
        self.module = import_fresh('handler_universal_offer')
        self.cls = self.module.UniversalOffer
        self.module.Misc.make_launch_button = lambda **kwargs: types.SimpleNamespace(**kwargs)
        self.module.settings.GRAPH_HOST = 'https://graph.example'
        self.module.me.bot = types.SimpleNamespace(send_photo=mock.AsyncMock(), send_video=mock.AsyncMock(), send_media_group=mock.AsyncMock())
        self.profile = dict(uuid='requester-uuid', first_name='Owner <name>')
        self.bank = ''
        self.module.Misc.get_bank_details = mock.AsyncMock(side_effect=lambda uuid: self.bank)
        self.save_bank = mock.AsyncMock(side_effect=self.put_bank)
        banking = mock.patch.dict(sys.modules, {'handler_callbacks': types.SimpleNamespace(put_banking=self.save_bank)})
        banking.start()
        self.addCleanup(banking.stop)
        async def answer(message, *args, **kwargs):
            sent = await FakeMessage.reply(message, *args, **kwargs)
            sent.is_answer = True
            return sent
        normal_send = mock.patch.object(FakeMessage, 'answer', answer, create=True)
        normal_send.start()
        self.addCleanup(normal_send.stop)
        self.offers = {}
        self.booking_active = []
        self.booking_history = []
        self.booking_lookup_failure = False
        self.calls = []
        self.api = mock.patch.object(self.module.Misc, 'api_request', mock.AsyncMock(side_effect=self.request), create=True)
        self.api.start()
        self.addCleanup(self.api.stop)

    async def test_trust_button_targets_executor_with_current_viewer(self):
        state, uid = await self.new()
        offer = self.offers[uid]
        offer['status'] = 'active'
        message = FakeMessage()
        await self.cls.show(message, {'uuid': 'different-viewer'}, offer)
        buttons = [b for row in message.replies[-1].reply_markup.inline_keyboard for b in row]
        trust = next(b for b in buttons if b.text == 'Доверия исполнителя')
        self.assertIn('user_trusts=requester-uuid', trust.redirect_path)
        self.assertIn('viewer_uuid=different-viewer', trust.redirect_path)
        self.assertFalse(any(b.text == 'Платежи клиентов' for b in buttons))
        self.assertNotIn('Перед бронированием согласуйте', message.replies[-1].text)
        owner_message = FakeMessage()
        await self.cls.show(owner_message, offer['owner'], offer)
        owner_buttons = [b for row in owner_message.replies[-1].reply_markup.inline_keyboard for b in row]
        self.assertNotIn('Доверия исполнителя', [b.text for b in owner_buttons])

    async def test_active_offer_map_button_selects_only_the_offer(self):
        _, uid = await self.new()
        offer = self.offers[uid]
        offer['status'] = 'active'
        for profile, label in ((offer['owner'], 'Карта участников'),
                               ({'uuid': 'visitor-uuid'}, 'Карта')):
            message = FakeMessage()
            await self.cls.show(message, profile, offer)
            buttons = [b for row in message.replies[-1].reply_markup.inline_keyboard for b in row]
            map_button = next(button for button in buttons if button.text == label)
            expected = ('https://doverabot.ru/offer/?service=on&participants=on&offer_sid=' + uid
                        if profile['uuid'] == offer['owner']['uuid'] else
                        'https://doverabot.ru/offer/?service=on&offer_sid=' + uid)
            self.assertEqual(map_button.redirect_path, expected)
            self.assertEqual(map_button.keep_user_data, 'on')
            self.assertEqual(sum(button.text in ('Карта', 'Карта участников') for button in buttons), 1)
            self.assertNotIn('referrer_sid', map_button.redirect_path)

    async def test_open_even_unavailable_clears_previous_booking_selection(self):
        for status in (200, 404):
            _, uid = await self.new()
            for callback_route in (False, True):
                state = FakeState({'booking_id': 77})
                with mock.patch.object(self.cls, 'request', mock.AsyncMock(return_value=(status, {'offer': self.offers[uid]}))):
                    if callback_route:
                        await self.module.service_callback(FakeCallback('svc:open:' + uid), state)
                    else:
                        await self.cls.open(FakeMessage(), state, self.profile, self.offers[uid]['offer_sid'])
                self.assertFalse(state.data)

    async def put_bank(self, message, state):
        self.assertEqual(state.data['uuid'], self.profile['uuid'])
        self.bank = message.text.strip()
        return 200, {}

    async def request(self, path, method, params=None, json=None):
        values = params if method == 'get' else json
        self.calls.append((path, method, copy.deepcopy(values)))
        if path == '/api/service/booking':
            if self.booking_lookup_failure:
                return 500, {}
            rows = self.booking_history if values.get('history') == 'history' else self.booking_active
            return 200, dict(bookings=copy.deepcopy(rows), total=len(rows), has_next=False)
        if method == 'post':
            uid = 'OfferSID%02d' % (len(self.offers) + 1)
            self.offers[uid] = dict(offer_sid=uid, owner=dict(uuid=values['user_uuid'], first_name='Owner <name>'), status='draft', draft_step='title', desc=[], title='')
            return 200, dict(offer=copy.deepcopy(self.offers[uid]))
        uid = values.get('uuid') if method == 'get' else values.get('offer_sid')
        if method == 'get' and values.get('offer_sid'):
            uid = next((key for key, value in self.offers.items() if value.get('offer_sid') == values['offer_sid']), None)
        if uid not in self.offers:
            return 404, {}
        offer = self.offers[uid]
        if method == 'put':
            if values['user_uuid'] != offer['owner']['uuid']:
                return 403, {}
            offer.update({k: v for k, v in values.items() if k not in ('tg_token', 'user_uuid', 'offer_sid')})
            if 'service_media' in values:
                offer['desc'] = copy.deepcopy(values['service_media'])
        return 200, dict(offer=copy.deepcopy(offer))

    async def test_service_booking_cta_uses_current_status_and_history(self):
        _, uid = await self.new()
        offer = self.offers[uid]
        offer['status'] = 'active'
        viewer = dict(uuid='visitor-uuid', first_name='Visitor')
        for status, label in (('awaiting_payment', 'Смотреть заявку'),
                              ('payment_proof_submitted', 'Смотреть заявку'),
                              ('confirmed', 'Смотреть бронь')):
            self.booking_active = [dict(id=7, status=status)]
            message = FakeMessage()
            await self.cls.show(message, viewer, offer)
            buttons = [b for row in message.replies[-1].reply_markup.inline_keyboard for b in row]
            self.assertIn(label, [b.text for b in buttons])
            self.assertNotIn('Бронировать', [b.text for b in buttons])
            self.assertNotIn('После подтверждения исполнителем получения аванса', message.replies[-1].text)
        self.booking_active = []
        self.booking_history = [dict(id=8, status='cancelled')]
        message = FakeMessage()
        await self.cls.show(message, viewer, offer)
        labels = [b.text for row in message.replies[-1].reply_markup.inline_keyboard for b in row]
        self.assertIn('Смотреть заявку', labels)
        self.assertIn('Бронировать снова', labels)
        self.assertIn('После подтверждения исполнителем получения аванса', message.replies[-1].text)
        self.booking_history = [dict(id=9, status='completed')]
        message = FakeMessage()
        await self.cls.show(message, viewer, offer)
        labels = [b.text for row in message.replies[-1].reply_markup.inline_keyboard for b in row]
        self.assertIn('Смотреть бронь', labels)
        self.assertIn('Бронировать снова', labels)
        self.assertIn('После подтверждения исполнителем получения аванса', message.replies[-1].text)
        self.booking_history = []
        message = FakeMessage()
        await self.cls.show(message, viewer, offer)
        book = next(b for row in message.replies[-1].reply_markup.inline_keyboard for b in row if b.text == 'Бронировать')
        self.assertEqual(book.callback_data, 'sb:new:' + uid)
        self.assertIn('После подтверждения исполнителем получения аванса', message.replies[-1].text)
        message = FakeMessage()
        await self.cls.show(message, viewer, offer, recipient_sid='friend0001')
        book = next(b for row in message.replies[-1].reply_markup.inline_keyboard for b in row if b.text == 'Бронировать')
        self.assertEqual(book.callback_data, 'sb:newp:' + uid + ':friend0001')
        self.assertIn('После подтверждения исполнителем получения аванса', message.replies[-1].text)
        offer['desc'] = [dict(file_type='photo', file_id='photo-id')]
        caption_message = FakeMessage()
        await self.cls.show(caption_message, viewer, offer)
        caption = self.module.me.bot.send_photo.call_args.kwargs['caption']
        self.assertIn('После подтверждения исполнителем получения аванса', caption)
        offer['description_text'] = 'Long description. ' * 100
        fallback_message = FakeMessage()
        await self.cls.show(fallback_message, viewer, offer)
        self.assertIsNone(self.module.me.bot.send_photo.call_args.kwargs['caption'])
        self.assertIn('После подтверждения исполнителем получения аванса', fallback_message.replies[-1].text)

    async def test_personal_link_keeps_referrer_in_explicit_create_button(self):
        _, uid = await self.new()
        self.offers[uid]['status'] = 'active'
        for sid in ('friend0001', 'friend0002'):
            link_sid = self.cls.parse_link(self.cls.link(self.offers[uid]['offer_sid']).split('svc-')[1])
            link_uid, referrer = uid, sid
            message = FakeMessage()
            await self.cls.show(message, dict(uuid='visitor-uuid'), self.offers[link_uid], recipient_sid=referrer)
            buttons = [b for row in message.replies[-1].reply_markup.inline_keyboard for b in row]
            self.assertIn('sb:newp:' + uid + ':' + sid, [getattr(b, 'callback_data', None) for b in buttons])
        message = FakeMessage()
        await self.cls.show(message, dict(uuid='visitor-uuid'), self.offers[uid], recipient_sid='friend0001')
        buttons = [b for row in message.replies[-1].reply_markup.inline_keyboard for b in row]
        self.assertIn('sb:newp:' + uid + ':friend0001', [getattr(b, 'callback_data', None) for b in buttons])

    def test_enrollment_and_personal_links_roundtrip_and_limits(self):
        uid = str(uuid4())
        offer_sid = 'OfferSID01'
        enrollment = self.cls.enrollment_link(offer_sid)
        personal = self.cls.personal_link(offer_sid, 'friend0001')
        self.assertLessEqual(len(enrollment.split('start=')[-1].encode()), 64)
        self.assertLessEqual(len(personal.split('start=')[-1].encode()), 64)
        self.assertEqual(self.cls.parse_enrollment_link(enrollment.split('svce-')[-1]), offer_sid)
        self.assertEqual(self.cls.parse_personal_link(personal.split('svcp-')[-1]), (offer_sid, 'friend0001'))
        with self.assertRaises(ValueError):
            self.cls.parse_personal_link('A' * 33)

    async def test_enrollment_reuses_changes_saves_and_reports_failure(self):
        _, uid = await self.new()
        offer = self.offers[uid]
        offer.update(status='active', owner=dict(uuid='owner-uuid', first_name='Owner'))
        self.cls.request.return_value = (200, dict(offer=offer))
        visitor = dict(uuid=self.profile['uuid'], username='friend0001')
        state = FakeState()
        self.bank = 'saved bank'
        prompt = FakeMessage()
        await self.cls.enrollment_prompt(prompt, state, visitor, offer)
        self.assertEqual(state.state, self.module.FSMService.ask)
        self.assertEqual({b.text for row in prompt.replies[-1].reply_markup.inline_keyboard for b in row},
                         {'Оставить', 'Изменить', 'Отмена'})
        self.assertEqual(state.data['enrollment'], True)
        self.assertEqual(state.data['bank_input'], False)
        await self.click('enrollcancel:' + uid, state)
        self.assertFalse(state.data)
        self.assertEqual(self.bank, 'saved bank')
        self.bank = ''
        missing_bank = FakeMessage()
        await self.cls.enrollment_prompt(missing_bank, state, visitor, offer)
        self.assertEqual(missing_bank.replies[-1].text, 'Напишите Ваши реквизиты для входящих переводов. Для СБП укажите телефон, банк и имя получателя.')
        self.assertEqual(state.state, self.module.FSMService.ask)
        await state.clear()
        self.bank = 'saved bank'
        await self.cls.enrollment_prompt(FakeMessage(), state, visitor, offer)
        self.cls.booking_request = mock.AsyncMock(return_value=(200, {'referrer_sid': 'friend0001', 'offer_sid': offer['offer_sid']}))
        message = FakeMessage()
        await self.cls.enrollment_complete(message, state, visitor, uid)
        self.cls.booking_request.assert_awaited_once_with(visitor, 'post', action='enroll', offer_sid=uid)
        self.assertIn(self.cls.personal_link('OfferSID01', 'friend0001'), message.replies[-1].text)
        state = FakeState(dict(service_sid=uid, enrollment=True, field='enroll_bank', bank_input=True,
                               uuid=visitor['uuid'], editing=False, pending={}))
        self.cls.booking_request.reset_mock()
        await self.module.service_input(FakeMessage('new bank'), state)
        self.assertEqual(self.save_bank.await_args.args[0].text, 'new bank')
        self.assertFalse(state.data)
        self.cls.booking_request.reset_mock()
        failed_bank_state = FakeState(dict(service_sid=uid, enrollment=True, field='enroll_bank', bank_input=True,
                                            uuid=visitor['uuid'], editing=False, pending={}))
        with mock.patch('handler_callbacks.put_banking', mock.AsyncMock(return_value=(400, {'message': 'bank failed'}))):
            await self.module.service_input(FakeMessage('bad bank'), failed_bank_state)
        self.cls.booking_request.assert_not_awaited()
        self.cls.booking_request.return_value = (400, dict(message='enrollment failed'))
        failed = FakeMessage()
        await self.cls.enrollment_complete(failed, FakeState(), visitor, uid)
        self.assertIn('enrollment failed', failed.replies[-1].text)

    async def test_enrollment_entry_resolves_sid_before_uuid_enrollment(self):
        _, uid = await self.new()
        offer = self.offers[uid]
        offer.update(status='active', owner=dict(uuid='owner-uuid', first_name='Owner'))
        request = mock.AsyncMock(return_value=(200, dict(offer=offer)))
        with mock.patch.object(self.cls, 'request', request):
            await self.cls.enroll(FakeMessage(), FakeState(), dict(uuid='visitor'), offer['offer_sid'])
        request.assert_awaited_once_with(mock.ANY, offer_sid=offer['offer_sid'])

    async def test_forwarded_invitation_confirms_each_authenticated_opener(self):
        _, uid = await self.new()
        offer = self.offers[uid]
        offer['status'] = 'active'
        self.bank = 'own bank'
        with mock.patch.object(self.cls, 'booking_request', mock.AsyncMock()) as enroll:
            for sid in ('Opener0001', 'Opener0002'):
                actor = dict(uuid=sid, username=sid)
                state = FakeState()
                enroll.reset_mock()
                enroll.return_value = (200, dict(offer_sid=offer['offer_sid'], referrer_sid=sid))
                await self.cls.enroll(FakeMessage(), state, actor, offer['offer_sid'])
                enroll.assert_not_awaited()
                self.module.Misc.get_bank_details.assert_awaited_with(sid)
                with mock.patch.object(self.cls, 'actor', mock.AsyncMock(return_value=actor)):
                    await self.module.service_callback(FakeCallback('svc:enrollchange:' + uid), state)
                    self.assertTrue(state.data['bank_input'])
                    await self.cls.enroll(FakeMessage(), state, actor, offer['offer_sid'])
                    await self.module.service_callback(FakeCallback('svc:enrollcancel:' + uid), state)
                    enroll.assert_not_awaited()
                    await self.cls.enroll(FakeMessage(), state, actor, offer['offer_sid'])
                    await self.module.service_callback(FakeCallback('svc:enrollkeep:' + uid), state)
                enroll.assert_awaited_once_with(actor, 'post', action='enroll', offer_sid=uid)
                self.assertFalse(state.data)
            enroll.reset_mock()
            for result in ((404, {}), (200, dict(offer=offer))):
                with mock.patch.object(self.cls, 'request', mock.AsyncMock(return_value=result)), \
                     mock.patch.object(self.module.Misc, 'api_request', mock.AsyncMock(return_value=(400, {}))):
                    message = FakeMessage()
                    await self.cls.open(message, FakeState(), actor, offer['offer_sid'], recipient_sid='Unknown001')
                    self.assertTrue(message.replies)
            enroll.assert_not_awaited()

    async def test_service_booking_lookup_failure_offers_personal_list(self):
        _, uid = await self.new()
        offer = self.offers[uid]
        offer['status'] = 'active'
        self.booking_lookup_failure = True
        message = FakeMessage()
        await self.cls.show(message, dict(uuid='visitor-uuid'), offer)
        self.assertIn('Не удалось получить статус заявки.', ''.join(reply.text for reply in message.replies))
        buttons = [b for row in message.replies[-1].reply_markup.inline_keyboard for b in row]
        self.assertIn('sb:list:o:a:0:-', [getattr(b, 'callback_data', None) for b in buttons])
        self.assertNotIn('Бронировать', [b.text for b in buttons])

    def use_real_attitude_writer(self, relation, bot):
        install_dependency_stubs(stub_common=False)
        sys.modules['me'].bot = bot
        common = import_fresh('common')

        async def api_request(*, data, **_kwargs):
            self.writer_requests.append(data)
            status, response = self.writer_responses.pop(0)
            if status == 200:
                relation['attitude'] = (common.Attitude.TRUST
                                        if int(data['operation_type_id']) == common.OperationType.TRUST else None)
                return status, dict(profile_from=self.writer_profile_from, profile_to=self.writer_profile_to)
            return status, response

        common.Misc.api_request = mock.AsyncMock(side_effect=api_request)
        common.Misc.make_launch_button = lambda **kwargs: types.SimpleNamespace(**kwargs)
        self.module.Misc.put_attitude = common.Misc.put_attitude
        return common, common.Misc.api_request

    async def test_trust_uses_real_writer_notifications_and_confirms_saved_relation(self):
        _, uid = await self.new()
        offer = self.offers[uid]
        offer.update(status='active', owner=dict(uuid='owner-uuid', first_name='Owner'))
        self.cls.request = mock.AsyncMock(return_value=(200, dict(offer=offer)))
        relation = {'attitude': None}
        owner = offer['owner']
        owner.update(username='owner', is_person=True, tg_data=[{'tg_uid': 2002}])
        sender = dict(uuid='requester-uuid', first_name='Requester', username='requester')
        bot = types.SimpleNamespace(send_message=mock.AsyncMock())
        self.writer_profile_from, self.writer_profile_to = sender, owner
        self.writer_requests = []
        self.writer_responses = [(200, {})]
        common, api = self.use_real_attitude_writer(relation, bot)
        relations = mock.AsyncMock(side_effect=lambda *_: (200, {'from_to': dict(relation)}))
        with mock.patch.object(self.module.Misc, 'call_response_relations', relations, create=True), \
             mock.patch.object(self.module.Misc, 'put_attitude', common.Misc.put_attitude, create=True):
            message = FakeMessage()
            await self.cls.show(message, dict(uuid='visitor-uuid'), offer)
            card = message.replies[-1]
            async def edit_markup(*, reply_markup):
                card.reply_markup = reply_markup
            card.edit_reply_markup = mock.AsyncMock(side_effect=edit_markup)
            callback = FakeCallback('svc:trust:' + uid)
            callback.message = card
            await self.module.service_callback(callback, FakeState())
            self.assertEqual(relation['attitude'], self.module.Attitude.TRUST)
            self.assertEqual(self.writer_requests[0]['operation_type_id'], '3')
            self.assertEqual(self.writer_requests[0]['user_id_to'], 'owner-uuid')
            self.assertEqual([call.args[0] for call in bot.send_message.await_args_list], [1001, 2002])

            self.writer_responses.append((400, {'code': 'already'}))
            callback = FakeCallback('svc:trust:' + uid)
            callback.message = card
            await self.module.service_callback(callback, FakeState())
            self.assertEqual(relation['attitude'], self.module.Attitude.TRUST)
            self.assertEqual(sum(call.args[0] == 2002 for call in bot.send_message.await_args_list), 1)
            self.assertEqual(card.reply_markup.inline_keyboard[0][0].text, 'Вы доверяете исполнителю')

            self.writer_responses.append((200, {}))
            await self.module.service_callback(callback, FakeState())
            self.assertIsNone(relation['attitude'])
            self.assertEqual(sum(call.args[0] == 2002 for call in bot.send_message.await_args_list), 2)
            self.assertEqual(card.reply_markup.inline_keyboard[0][0].text, 'Поставить доверие')

            self.writer_responses.append((500, {}))
            saved_markup = card.reply_markup
            await self.module.service_callback(callback, FakeState())
            self.assertIs(card.reply_markup, saved_markup)
            self.assertIsNone(relation['attitude'])
            self.assertEqual(sum(call.args[0] == 2002 for call in bot.send_message.await_args_list), 2)

            self.writer_responses.append((200, {}))
            async def fail_recipient_notification(chat_id, **_kwargs):
                if chat_id == 2002:
                    raise RuntimeError('notification failed')
            bot.send_message.side_effect = fail_recipient_notification
            before = len(self.writer_requests)
            await self.module.service_callback(callback, FakeState())
            self.assertEqual(len(self.writer_requests), before + 1)
            self.assertEqual(relation['attitude'], self.module.Attitude.TRUST)
            self.assertEqual(card.reply_markup.inline_keyboard[0][0].text, 'Вы доверяете исполнителю')

    async def test_trust_relation_failure_hides_write_action(self):
        _, uid = await self.new()
        offer = self.offers[uid]
        offer.update(status='active', owner=dict(uuid='owner-uuid', first_name='Owner'))
        with mock.patch.object(self.module.Misc, 'call_response_relations',
                               mock.AsyncMock(return_value=(500, {})), create=True), \
             mock.patch.object(self.module.Misc, 'put_attitude', mock.AsyncMock(), create=True) as put:
            message = FakeMessage()
            await self.cls.show(message, dict(uuid='visitor-uuid'), offer)
        self.assertIn('Не удалось получить отношение к исполнителю.', ''.join(r.text for r in message.replies))
        self.assertNotIn('Доверяю исполнителю', [b.text for row in message.replies[-1].reply_markup.inline_keyboard for b in row])
        put.assert_not_awaited()
        with mock.patch.object(self.module.Misc, 'call_response_relations',
                               mock.AsyncMock(return_value=(200, {})), create=True), \
             mock.patch.object(self.module.Misc, 'put_attitude', mock.AsyncMock(), create=True) as put:
            callback = FakeCallback('svc:trust:' + uid)
            await self.module.service_callback(callback, FakeState())
        put.assert_not_awaited()

    async def test_inline_trust_twice_preserves_personal_booking_and_errors(self):
        _, uid = await self.new()
        offer = self.offers[uid]
        offer.update(status='active', owner=dict(uuid='owner-uuid', first_name='Owner'))
        self.cls.request = mock.AsyncMock(return_value=(200, dict(offer=offer)))
        self.cls.trust_state = mock.AsyncMock(side_effect=[(True, None), (True, None),
                                                           (True, self.module.Attitude.TRUST),
                                                           (True, self.module.Attitude.TRUST), (True, None)])
        message = FakeMessage()
        await self.cls.show(message, self.profile, offer, recipient_sid='AbCdEf0123')
        card = message.replies[-1]
        self.assertEqual(card.reply_markup.inline_keyboard[0][0].text, 'Поставить доверие')
        self.assertTrue(card.reply_markup.inline_keyboard[1][0].callback_data.startswith('svc:share:'))
        original = card.reply_markup
        callbacks = [[getattr(b, 'callback_data', None) for b in row] for row in original.inline_keyboard]
        self.assertIn('sb:newp:' + uid + ':AbCdEf0123', [b for row in callbacks for b in row])
        self.assertNotIn('Платежи клиентов', [b.text for row in original.inline_keyboard for b in row])
        async def edit(*, reply_markup):
            card.reply_markup = reply_markup
        card.edit_reply_markup = mock.AsyncMock(side_effect=edit)
        callback = FakeCallback('svc:trust:' + uid)
        callback.message = card
        writer = mock.AsyncMock()
        with mock.patch.object(self.module.Misc, 'put_attitude', writer, create=True):
            await self.module.service_callback(callback, FakeState())
            await self.module.service_callback(callback, FakeState())
        self.assertEqual(writer.await_count, 2)
        self.assertEqual(writer.await_args_list[0].args[0]['operation_type_id'], 3)
        self.assertEqual(writer.await_args_list[1].args[0]['operation_type_id'], 4)
        self.assertEqual(card.reply_markup.inline_keyboard[0][0].text, 'Поставить доверие')
        self.assertEqual([[getattr(b, 'callback_data', None) for b in row] for row in card.reply_markup.inline_keyboard], callbacks)
        self.assertEqual(card.replies, [])
        self.assertEqual(original.inline_keyboard[0][0].text, 'Поставить доверие')
        self.assertEqual(card.edit_reply_markup.await_count, 2)

    async def test_referral_qr_roles_short_id_and_fallback(self):
        _, uid = await self.new()
        offer = self.offers[uid]
        offer.update(status='active')
        qr = BytesIO(b'image'); qr.name = 'qr.jpg'
        self.module.Misc.get_qrcode = mock.AsyncMock(return_value=qr)
        for profile, expected in ((self.profile, [self.cls.link('OfferSID01')]),
                                  (dict(uuid='visitor'), [self.cls.link('OfferSID01')])):
            for fails in (False, True):
                self.module.Misc.get_qrcode.reset_mock()
                self.module.me.bot.send_photo.reset_mock()
                self.module.me.bot.send_photo.side_effect = RuntimeError('offline') if fails else None
                with mock.patch.object(self.module.Misc, 'post_tg_user', mock.AsyncMock(return_value=(200, profile))):
                    callback = await self.click('share:' + uid, FakeState())
                self.assertEqual([c.args[1] for c in self.module.Misc.get_qrcode.await_args_list], expected)
                texts = [m.text for m in callback.message.replies] if fails else [c.kwargs['caption'] for c in self.module.me.bot.send_photo.await_args_list]
                self.assertEqual(len(texts), len(expected))
                for link, text in zip(expected, texts):
                    self.assertIn(link, text)
                if profile['uuid'] != self.profile['uuid']:
                    self.assertFalse(any('svce-' in text for text in texts))
        sid = 'AbCdEf0123'
        self.cls.booking_request = mock.AsyncMock(return_value=(200, dict(referrer_sid=sid, offer_sid=self.offers[uid]['offer_sid'])))
        for fails in (False, True):
            self.module.me.bot.send_photo.reset_mock()
            self.module.me.bot.send_photo.side_effect = RuntimeError('offline') if fails else None
            message = FakeMessage()
            message.from_user.username = None
            await self.cls.enrollment_complete(message, FakeState(), dict(uuid='visitor'), uid)
            link = self.cls.personal_link('OfferSID01', sid)
            self.assertEqual(self.cls.parse_personal_link(link.split('svcp-')[1]), ('OfferSID01', sid))
            self.assertEqual(self.cls.parse_link(self.cls.link('OfferSID01').split('svc-')[1]), 'OfferSID01')
            self.assertEqual(self.module.Misc.get_qrcode.call_args.args[1], link)
            sent = message.replies[-1] if fails else types.SimpleNamespace(**self.module.me.bot.send_photo.call_args.kwargs)
            self.assertIn(link, sent.text if fails else sent.caption)
            self.assertIn('Аванс при бронировании получит', sent.text if fails else sent.caption)
            self.assertEqual(sent.reply_markup.inline_keyboard[0][0].text, 'К оферу')

    async def new(self):
        state = FakeState()
        await self.cls.start(FakeMessage('/offer'), state)
        sid = state.data['service_sid']
        return state, sid

    async def click(self, action, state):
        if action.startswith('done:') and action.count(':') == 1:
            action = 'done:' + state.data.get('media_token', '') + ':' + action.split(':')[1]
        callback = FakeCallback('svc:' + action)
        await self.module.service_callback(callback, state)
        return callback

    async def test_create_resume_skip_and_actor_isolation(self):
        state, uid = await self.new()
        await self.module.service_input(FakeMessage('Урок'), state)
        with mock.patch.object(self.module.Misc, 'post_tg_user', mock.AsyncMock(return_value=(200, dict(uuid='other-owner')))):
            other, other_uid = await self.new()
        self.assertNotEqual(uid, other_uid)
        state = FakeState()  # Loss of FSM does not lose accepted fields/cursor.
        await self.click('resume:' + uid, state)
        self.assertEqual(state.data['field'], 'description_text')
        await self.module.service_input(FakeMessage('Описание'), state)
        for invalid in ('0', '-1', 'NaN', 'Infinity', '1.001'):
            invalid_message = FakeMessage(invalid)
            await self.module.service_input(invalid_message, state)
            self.assertEqual(state.data['field'], 'advance_amount')
            self.assertEqual(invalid_message.replies[-1].text, 'Введите положительную сумму с точностью до копейки.')
        await self.module.service_input(FakeMessage('123,45'), state)
        self.assertEqual(self.offers[uid]['advance_amount'], '123.45')
        self.assertEqual(self.offers[uid]['draft_step'], 'bank')
        await self.module.service_input(FakeMessage('Test payment details'), state)
        photo = FakeMessage(); photo.photo = [types.SimpleNamespace(file_id='saved-photo')]
        await self.module.service_input(photo, state)
        self.assertEqual(self.offers[uid]['desc'][0]['file_id'], 'saved-photo')
        await self.click('done:' + uid, state)
        location = FakeMessage()
        location.location = types.SimpleNamespace(latitude=55.75, longitude=37.62)
        await self.module.service_input(location, state)
        self.assertEqual(self.offers[uid]['latitude'], 55.75)
        self.assertEqual(self.offers[uid]['longitude'], 37.62)
        self.assertEqual(self.offers[uid]['address'], '')
        for pair in (' +90.0 , -180.0 ', '-90, 180'):
            await self.click('field:place:' + uid, state)
            await self.module.service_input(FakeMessage(pair), state)
            self.assertEqual(self.offers[uid]['address'], '')
            self.assertEqual(self.offers[uid]['latitude'], float(pair.strip().split(',')[0]))
            self.assertEqual(self.offers[uid]['longitude'], float(pair.strip().split(',')[1]))
        reopened = FakeMessage()
        await self.cls.open(reopened, FakeState(), self.profile, uid)
        self.assertEqual((self.offers[uid]['latitude'], self.offers[uid]['longitude']), (-90.0, 180.0))
        for pair in ('91, 0', '0, -181', 'NaN, 0', '0, Infinity'):
            await self.click('field:place:' + uid, state)
            old_point = (self.offers[uid]['latitude'], self.offers[uid]['longitude'])
            before = len([call for call in self.calls if call[1] == 'put'])
            invalid_message = FakeMessage(pair)
            await self.module.service_input(invalid_message, state)
            self.assertIn('широту', invalid_message.replies[-1].text)
            self.assertEqual(state.data['field'], 'place')
            self.assertEqual((self.offers[uid]['latitude'], self.offers[uid]['longitude']), old_point)
            self.assertEqual(len([call for call in self.calls if call[1] == 'put']), before)
        await self.click('field:place:' + uid, state)
        await self.module.service_input(FakeMessage('Москва, Россия'), state)
        self.assertEqual(self.offers[uid]['address'], 'Москва, Россия')
        self.assertIsNone(self.offers[uid]['latitude'])
        self.assertIsNone(self.offers[uid]['longitude'])
        self.offers[uid].update(contact_text='@contact', draft_step='contact_text')
        await self.click('resume:' + uid, state)
        self.assertEqual(state.data['field'], 'friend_terms')
        self.assertIn('Контакт: @contact', self.cls.card_text(self.offers[uid]))
        self.assertNotIn('Контакт:', self.cls.card_text({}))
        await self.click('skip:' + uid, state)
        self.assertEqual(self.offers[uid]['friend_terms'], '')
        self.assertEqual(self.offers[uid]['draft_step'], 'preview')
        self.assertEqual(self.offers[other_uid]['draft_step'], 'title')
        with mock.patch.object(self.module.Misc, 'post_tg_user', mock.AsyncMock(return_value=(200, dict(uuid='visitor')))):
            before = len([c for c in self.calls if c[1] == 'put'])
            await self.click('active:' + uid, FakeState())
            self.assertEqual(len([c for c in self.calls if c[1] == 'put']), before)

    async def test_cancel_save_status_and_fresh_open(self):
        state, uid = await self.new()
        self.offers[uid].update(title='Original', status='active')
        await self.click('field:title:' + uid, state)
        await self.click('open:' + uid, state)
        self.assertEqual(self.offers[uid]['title'], 'Original')
        await self.click('field:title:' + uid, state)
        await self.module.service_input(FakeMessage('Saved'), state)
        self.assertEqual(self.offers[uid]['title'], 'Saved')
        self.assertEqual(state.data, {})
        for status in ('paused', 'active', 'archived'):
            await self.click(status + ':' + uid, state)
            self.assertEqual(self.offers[uid]['status'], status)
        message = FakeMessage()
        await self.cls.open(message, FakeState(), self.profile, self.offers[uid]['offer_sid'])
        self.assertIn('Saved', message.replies[0].text)
        self.assertEqual(self.offers[uid]['offer_sid'], uid)
        # A stale Save cannot apply another offer's pending edit.
        other_state, other_uid = await self.new()
        await self.click('save:' + uid, other_state)
        self.assertEqual(other_state.data['service_sid'], other_uid)

    async def test_media_album_replacement_and_long_complete_text(self):
        state, uid = await self.new()
        offer = self.offers[uid]
        offer.update(status='active', title='Lesson', description_text='🙂<&>' * 1800)
        await self.click('field:media:' + uid, state)
        for index in range(11):
            message = FakeMessage(); message.message_id = index
            message.video = types.SimpleNamespace(file_id='video-%s' % index)
            await self.module.service_input(message, state)
        self.assertEqual(len(state.data['pending']['service_media']), 10)
        self.assertEqual(offer['desc'], [])
        await self.click('done:' + uid, state)
        await self.click('save:' + uid, state)
        self.assertEqual(len(offer['desc']), 10)
        bot = self.module.me.bot
        bot.send_media_group.reset_mock()
        message = FakeMessage()
        await self.cls.show(message, self.profile, offer)
        self.assertEqual([item.media for item in bot.send_media_group.call_args.kwargs['media']], ['video-%s' % i for i in range(10)])
        rendered = ''.join(reply.text for reply in message.replies)
        body, footer = rendered.rsplit('\n\n<a href=', 1)
        self.assertEqual(html.unescape(body), self.cls.card_text(offer))
        self.assertTrue(all(len(reply.text.encode('utf-16-le')) // 2 <= 4096 for reply in message.replies))
        self.assertTrue(all(reply.is_answer for reply in message.replies))
        self.assertEqual(rendered.count('Открыть офер'), 1)
        self.assertIn('Owner &lt;name&gt;', message.replies[-1].text)
        self.assertIsNotNone(message.replies[-1].reply_markup)
        # Source message IDs are not needed to render a saved single file.
        offer.update(desc=[dict(file_type='photo', file_id='only-id')], description_text='short')
        await self.cls.show(FakeMessage(), self.profile, offer)
        self.assertEqual(bot.send_photo.call_args.kwargs['photo'], 'only-id')
        self.assertIn('short', bot.send_photo.call_args.kwargs['caption'])
        offer.update(desc=[dict(file_type='photo', file_id=str(i)) for i in range(3)])
        message = FakeMessage()
        await self.cls.show(message, self.profile, offer)
        self.assertEqual(len(message.replies), 1)
        self.assertIn('short', message.replies[0].text)
        self.assertIn('Открыть офер', message.replies[0].text)

    async def test_unavailable_media_keeps_text_and_replacement_controls(self):
        state, uid = await self.new()
        offer = self.offers[uid]
        offer.update(desc=[dict(file_type='photo', file_id='missing')])
        self.module.me.bot.send_photo.side_effect = self.module.TelegramBadRequest('missing')
        message = FakeMessage()
        await self.cls.show(message, self.profile, offer)
        self.assertIn('Замените', message.replies[0].text)
        self.assertIsNotNone(message.replies[-1].reply_markup)

    async def test_all_tabs_page_past_fifty_via_callbacks(self):
        async def pages(path, method, params):
            if path == '/api/service/booking':
                return 200, dict(pending_counts={})
            self.assertEqual(params['tg_token'], '123:test')
            self.assertEqual(params.get('owner_uuid', params.get('uuid')), self.profile['uuid'])
            offset = params['offset']
            items = [dict(uuid=str(uuid4()), offer_sid='OfferSID%04d' % i, title='Offer %s' % i, question='Offer %s' % i) for i in range(offset, min(offset + params['number'], 53))]
            if path == '/api/offer/list':
                items = [dict(offer=item) for item in items]
            return 200, dict(offers=items, has_next=offset + 5 < 53)
        with mock.patch.object(self.module.Misc, 'api_request', mock.AsyncMock(side_effect=pages)):
            for kind in ('service', 'rental', 'survey'):
                seen = []
                for page in range(11):
                    cb = await self.click('list:%s:all:%s' % (kind, page), FakeState())
                    buttons = [b for row in cb.message.replies[-1].reply_markup.inline_keyboard for b in row]
                    seen.extend(b.text for b in buttons if b.text.startswith('Offer '))
                    self.assertEqual(any(b.text == 'Вперёд →' for b in buttons), page < 10)
                self.assertEqual(seen, ['Offer %s' % i for i in range(53)])
                cb = await self.click('list:%s:all:9' % kind, FakeState())
                self.assertIn('страница 10', cb.message.replies[-1].text)
            cb = await self.click('list:service:paused:0', FakeState())
            controls = [b.callback_data for row in cb.message.replies[-1].reply_markup.inline_keyboard for b in row]
            self.assertIn('svc:list:service:paused:1', controls)

    async def test_failed_save_keeps_pending_edit(self):
        state, uid = await self.new()
        await self.click('field:title:' + uid, state)
        original = self.request
        async def fail(path, method, **kwargs):
            return (500, {}) if method == 'put' else await original(path, method, **kwargs)
        with mock.patch.object(self.module.Misc, 'api_request', mock.AsyncMock(side_effect=fail)):
            await self.module.service_input(FakeMessage('New'), state)
        self.assertEqual(state.data['field'], 'title')
        self.assertEqual(self.offers[uid]['title'], '')
        await self.module.service_input(FakeMessage('Retry'), state)
        self.assertEqual(self.offers[uid]['title'], 'Retry')
        stale = FakeState(dict(service_sid=uid, field='save', editing=True, pending={'title': 'obsolete'}))
        await self.click('save:' + uid, stale)
        self.assertEqual(self.offers[uid]['title'], 'Retry')

    async def test_bank_keep_change_cancel_and_private_shared_profile(self):
        state, uid = await self.new()
        self.offers[uid]['draft_step'] = 'bank'
        self.bank = '<private bank>'
        cb = await self.click('resume:' + uid, state)
        self.assertIn('&lt;private bank&gt;', cb.message.replies[-1].text)
        await self.click('bankkeep:' + uid, state)
        self.assertEqual(self.offers[uid]['draft_step'], 'media')
        self.save_bank.assert_not_awaited()
        await self.click('field:bank:' + uid, state)
        await self.click('bankchange:' + uid, state)
        await self.click('open:' + uid, state)
        self.assertEqual(self.bank, '<private bank>')
        await self.click('field:bank:' + uid, state)
        await self.click('bankchange:' + uid, state)
        changed = FakeMessage('New bank')
        await self.module.service_input(changed, state)
        self.assertEqual(state.data, {})
        self.assertEqual(self.bank, 'New bank')
        self.assertNotIn('New bank', ''.join(m.text for m in changed.replies))
        second, other_uid = await self.new()
        cb = await self.click('field:bank:' + other_uid, second)
        self.assertIn('New bank', cb.message.replies[-1].text)
        before = self.save_bank.await_count
        with mock.patch.object(self.module.Misc, 'post_tg_user', mock.AsyncMock(return_value=(200, dict(uuid='visitor')))):
            await self.click('bankchange:' + other_uid, second)
            await self.module.service_input(FakeMessage('forged'), second)
        self.assertEqual(self.save_bank.await_count, before)
        self.assertNotIn('New bank', self.cls.card_text(self.offers[other_uid]))
        self.bank = '<&🙂>' * 1000
        cb = await self.click('field:bank:' + other_uid, second)
        self.assertEqual(''.join(html.unescape(m.text) for m in cb.message.replies[:-1]), self.bank)
        self.assertTrue(all(len(m.text.encode('utf-16-le')) // 2 <= 4096 for m in cb.message.replies))

    async def test_bank_failure_and_saved_profile_cursor_retry(self):
        state, uid = await self.new()
        self.offers[uid]['draft_step'] = 'bank'
        await self.click('resume:' + uid, state)
        self.save_bank.side_effect = lambda *args: (500, {})
        await self.module.service_input(FakeMessage('Fail bank'), state)
        self.save_bank.side_effect = self.put_bank
        self.assertEqual(self.bank, '')
        self.assertEqual(state.data['field'], 'bank')
        original = self.request
        async def fail_cursor(path, method, **kwargs):
            return (500, {}) if method == 'put' else await original(path, method, **kwargs)
        with mock.patch.object(self.module.Misc, 'api_request', mock.AsyncMock(side_effect=fail_cursor)):
            message = FakeMessage('Saved profile')
            await self.module.service_input(message, state)
        self.assertEqual(self.bank, 'Saved profile')
        self.assertEqual(self.offers[uid]['draft_step'], 'bank')
        self.assertFalse(state.data['bank_input'])
        state = FakeState()
        await self.click('resume:' + uid, state)
        await self.click('bankkeep:' + uid, state)
        self.assertEqual(self.offers[uid]['draft_step'], 'media')
        # Old Keep cannot move a different current field.
        before = len(self.calls)
        await self.click('bankkeep:' + uid, state)
        self.assertFalse(any(c[1] == 'put' for c in self.calls[before:]))

    async def test_media_session_cancel_stale_controls_and_retry(self):
        state, uid = await self.new()
        old = [dict(file_type='photo', file_id='old', chat_id=1, message_id=1)]
        self.offers[uid].update(desc=old, status='active')
        await self.click('field:media:' + uid, state)
        first_token = state.data['media_token']
        messages = []
        for i in range(2):
            message = FakeMessage(); message.message_id = i + 10
            message.photo = [types.SimpleNamespace(file_id='new-%s' % i)]
            await self.module.service_input(message, state)
            messages.append(message)
        controls = messages[0].replies[-1].reply_markup.inline_keyboard[0]
        self.assertEqual([b.text for b in controls], ['Готово', 'Отмена'])
        self.assertTrue(all(len(b.callback_data.encode()) <= 64 for b in controls))
        self.assertEqual(messages[1].replies[-1].text, 'Медиа принято: 2 из 10')
        await self.module.service_input(messages[1], state)
        self.assertEqual(len(state.data['pending']['service_media']), 2)
        await self.click(controls[1].callback_data[4:], state)
        self.assertEqual(self.offers[uid]['desc'], old)
        await self.click('field:media:' + uid, state)
        before = len(self.calls)
        for action in ('done', 'cancel'):
            await self.click('%s:%s:%s' % (action, first_token, uid), state)
        self.assertFalse(any(c[1] == 'put' for c in self.calls[before:]))
        self.assertEqual(state.data['field'], 'media')
        await self.click('done:' + uid, state)
        self.assertEqual(self.offers[uid]['desc'], old)
        await self.module.service_input(messages[0], state)
        token = state.data['media_token']
        original = self.request
        async def fail(path, method, **kwargs):
            return (500, {}) if method == 'put' else await original(path, method, **kwargs)
        with mock.patch.object(self.module.Misc, 'api_request', mock.AsyncMock(side_effect=fail)):
            await self.click('done:' + uid, state)
        self.assertEqual(self.offers[uid]['desc'], old)
        self.assertEqual(len(state.data['pending']['service_media']), 1)
        await self.click('done:' + uid, state)
        self.assertEqual(self.offers[uid]['desc'][0]['file_id'], 'new-0')
        await self.click('field:title:' + uid, state)
        await self.click('cancel:%s:%s' % (token, uid), state)
        self.assertEqual(state.data['field'], 'title')
        other, other_uid = await self.new()
        await self.click('field:media:' + other_uid, other)
        await self.click('cancel:%s:%s' % (token, uid), other)
        self.assertEqual(other.data['service_sid'], other_uid)
        # Creation keeps accepted uploads on Cancel, including pre-release FSMs.
        self.offers[other_uid]['draft_step'] = 'media'
        await self.click('resume:' + other_uid, other)
        other.data.pop('media_token')
        await self.module.service_input(messages[0], other)
        token = other.data['media_token']
        before = len(self.calls)
        with mock.patch.object(self.module.Misc, 'post_tg_user', mock.AsyncMock(return_value=(200, dict(uuid='visitor')))):
            await self.click('done:%s:%s' % (token, other_uid), other)
            await self.click('cancel:%s:%s' % (token, other_uid), other)
        self.assertFalse(any(c[1] == 'put' for c in self.calls[before:]))
        self.assertEqual(other.data['field'], 'media')
        await self.click('cancel:%s:%s' % (token, other_uid), other)
        self.assertEqual(self.offers[other_uid]['desc'][0]['file_id'], 'new-0')
        self.assertEqual(self.offers[other_uid]['draft_step'], 'media')

    async def test_draft_navigation_and_owner_controls(self):
        state, uid = await self.new()
        for step, expected in [('bank', ['Продолжить заполнение', 'Редактировать', 'Карта участников']),
                               ('preview', ['Опубликовать', 'Редактировать', 'Карта участников'])]:
            self.offers[uid]['draft_step'] = step
            cb = await self.click('open:' + uid, state)
            labels = [b.text for row in cb.message.replies[-1].reply_markup.inline_keyboard for b in row]
            self.assertEqual(labels, expected)
            map_button = next(b for row in cb.message.replies[-1].reply_markup.inline_keyboard for b in row if b.text == 'Карта участников')
            self.assertIn('participants=on', map_button.redirect_path, 'eligible draft owner uses participant map')
        await self.click('edit:' + uid, state)
        cb = await self.click('open:' + uid, state)
        self.assertIn(self.cls.link('OfferSID01'), cb.message.replies[-1].text)
        self.offers[uid]['status'] = 'active'
        message = FakeMessage()
        await self.cls.show(message, dict(uuid='visitor'), self.offers[uid])
        self.assertFalse(any(b.text == 'Редактировать' for row in message.replies[-1].reply_markup.inline_keyboard for b in row))

    async def test_service_contact_reuses_delivery_and_preserves_rental(self):
        state, uid = await self.new()
        self.offers[uid].update(status='active', owner=dict(uuid='master', first_name='Master'))
        rental = import_fresh('handler_rental')
        rental.bot = types.SimpleNamespace(send_message=mock.AsyncMock())
        cb = await self.click('contact:' + uid, state)
        self.assertEqual(cb.message.replies[-1].text, 'Напишите сообщение мастеру.')
        self.assertEqual(state.data, dict(user_uuid=self.profile['uuid'], offer_sid=uid, kind='service'))
        response = dict(owner=dict(tg_data=[dict(tg_uid=42)]), offer=dict(title='Service'))
        api = mock.AsyncMock(return_value=(200, response))
        with mock.patch.object(self.module.Misc, 'api_request', api):
            message = FakeMessage('Hello <master>'); message.from_user.username = None
            await rental.process_rental_contact(message, state)
            self.assertEqual(api.call_args.kwargs['json']['kind'], 'service')
            self.assertIn('Запрос по услуге:', rental.bot.send_message.call_args.kwargs['text'])
            self.assertIn('Hello &lt;master&gt;', rental.bot.send_message.call_args.kwargs['text'])
            self.assertIn('передано', message.replies[-1].text)
            self.assertEqual(state.data, {})
            # Legacy rental keeps its original payload and copy.
            rental_state = FakeState(dict(user_uuid=self.profile['uuid'], offer_uuid=uid))
            await rental.process_rental_contact(FakeMessage('Rental'), rental_state)
            self.assertNotIn('kind', api.call_args.kwargs['json'])
            self.assertIn('Запрос по объявлению проката:', rental.bot.send_message.call_args.kwargs['text'])
            rental.bot.send_message.side_effect = rental.TelegramForbiddenError('blocked')
            state = FakeState(dict(user_uuid=self.profile['uuid'], offer_sid=uid, kind='service'))
            message = FakeMessage('Retry')
            await rental.process_rental_contact(message, state)
            self.assertIn('не удалось', message.replies[-1].text)
            api.reset_mock()
            await rental.process_rental_contact(FakeMessage('Forged'), FakeState(dict(user_uuid='forged', offer_uuid=uid)))
            api.assert_not_awaited()
        for status in ('draft', 'paused', 'archived'):
            self.offers[uid]['status'] = status
            state = FakeState()
            await self.click('contact:' + uid, state)
            self.assertEqual(state.data, {})
        self.offers[uid].update(status='active', owner=self.profile)
        await self.click('contact:' + uid, state)
        self.assertEqual(state.data, {})

    async def test_legacy_service_state_and_callbacks_require_reopen(self):
        state = FakeState(dict(service_uuid=str(uuid4()), field='title', editing=True))
        message = FakeMessage('Must not save')
        await self.module.service_input(message, state)
        self.assertEqual(state.data, {})
        self.assertIn('Откройте офер заново', message.replies[-1].text)
        self.assertEqual(self.calls, [])
        callback = await self.click('open:' + str(uuid4()), FakeState())
        self.assertIn('Откройте офер заново', callback.message.replies[-1].text)
        self.assertEqual(self.calls, [])

    def test_compact_links_roundtrip_and_validation(self):
        for sid in ('AbCdEf1234', '0123456789'):
            self.assertEqual(self.cls.parse_link(self.cls.link(sid).split('svc-')[1]), sid)
            self.assertEqual(self.cls.parse_enrollment_link(self.cls.enrollment_link(sid).split('svce-')[1]), sid)
        uid = str(uuid4())
        internal = 'A' * 22
        for old in (uid, internal, internal + '-friend0001'):
            for parser in (self.cls.parse_link, self.cls.parse_enrollment_link, self.cls.parse_personal_link):
                with self.assertRaises(ValueError):
                    parser(old)
        for payload in ('', 'A' * 21, 'A' * 23, 'A' * 21 + 'B', 'A' * 21 + '=',
                        'A' * 21 + '/', 'A' * 21 + 'é', '-' * 36):
            with self.assertRaises(ValueError):
                self.cls.parse_payload(payload)
        personal = self.cls.personal_link('OfferSID01', 'friend0001')
        self.assertEqual(self.cls.parse_personal_link(personal.split('svcp-')[1]), ('OfferSID01', 'friend0001'))
        self.assertEqual(self.cls.parse_link(self.cls.link('OfferSID01').split('svc-')[1]), 'OfferSID01')
        with self.assertRaises(ValueError):
            self.cls.parse_link(self.cls.link('OfferSID01').split('svc-')[1] + '-bad')

    def test_share_caption_optional_terms_and_length(self):
        uid = str(uuid4())
        link = self.cls.link('OfferSID01')
        master = self.module.Misc.get_start_deeplink(uid, https=True)
        for title, name, terms in [('Title', '', ''), ('Title', 'Master', '😀<&>' * 2000),
                                    ('😀<&>' * 2000, '😀<&>' * 2000, '😀<&>' * 2000)]:
            offer = dict(title=title, owner=dict(uuid=uid, first_name=name), friend_terms=terms)
            personal = self.cls.share_caption(offer, link, support_user=dict(uuid=str(uuid4()), first_name='😀<&>' * 2000))
            self.assertLessEqual(len(personal.encode('utf-16-le')) // 2, 1024)
            self.assertLess(personal.index(link), personal.index('Аванс при бронировании получит'))
            same_owner = self.cls.share_caption(offer, link, support_user=dict(uuid=uid, first_name='Owner'))
            self.assertNotIn('Аванс при бронировании получит', same_owner)
            caption = self.cls.share_caption(offer, link)
            self.assertLessEqual(len(caption.encode('utf-16-le')) // 2, 1024)
            self.assertTrue(caption.endswith('Ссылка: ' + link))
            self.assertIn('<a href="' + master + '">', caption)
            self.assertEqual('Скидка:' in caption, False)
            if terms and len(terms) < 100:
                self.assertIn('\n' + html.escape(terms[:1]), caption)
            self.assertNotIn('😀<&>', caption)
            if not name:
                self.assertIn('>Исполнитель</a>', caption)
            if len(terms) > 1024:
                self.assertIn('…', caption)
            if title == 'Title':
                self.assertTrue(caption.startswith('Title\n'))

    async def test_common_share_url_qr_and_stale_status(self):
        state, uid = await self.new()
        self.offers[uid].update(status='active', title='<title>', friend_terms='discount <&>')
        qr = BytesIO(b'fake image'); qr.name = 'qr.jpg'
        self.module.Misc.get_qrcode = mock.AsyncMock(return_value=qr)
        urls = []
        before = len([c for c in self.calls if c[1] != 'get'])
        for profile in (self.profile, dict(uuid='visitor', first_name='No username')):
            with mock.patch.object(self.module.Misc, 'post_tg_user', mock.AsyncMock(return_value=(200, profile))):
                await self.click('share:' + uid, FakeState())
            sent = self.module.me.bot.send_photo.call_args_list[0].kwargs
            qr_profile, qr_url = self.module.Misc.get_qrcode.call_args_list[0].args
            urls.append(qr_url)
            self.assertEqual(sent['parse_mode'], 'HTML')
            master = self.module.Misc.get_start_deeplink(self.profile['uuid'], https=True)
            self.assertTrue(sent['caption'].startswith('Скидка для друзей\n\n&lt;title&gt;'))
            self.assertIn('Ссылка для друзей: ' + qr_url, sent['caption'])
            self.assertNotIn('Аванс при бронировании получит', sent['caption'])
            message = FakeMessage()
            await self.cls.show(message, profile, self.offers[uid])
            self.assertIn(html.escape(qr_url), message.replies[-1].text)
            self.assertTrue(qr_profile['username'])
            self.assertNotIn('photo', qr_profile)
        self.assertEqual(urls, [self.cls.link('OfferSID01')] * 2)
        self.assertEqual(len([c for c in self.calls if c[1] != 'get']), before)
        visitor = dict(uuid='visitor', first_name='Friend', username='friend0001')
        with mock.patch.object(self.module.Misc, 'post_tg_user', mock.AsyncMock(return_value=(200, visitor))):
            cb = await self.click('share:' + uid, state)
        self.assertEqual(self.module.Misc.get_qrcode.call_args.args[1], self.cls.link('OfferSID01'))
        self.assertNotIn(self.cls.enrollment_link('OfferSID01'), self.module.me.bot.send_photo.call_args_list[-1].kwargs['caption'])
        self.module.me.bot.send_photo.side_effect = ValueError('send failed')
        cb = await self.click('share:' + uid, state)
        self.assertIn(self.cls.link('OfferSID01'), cb.message.replies[-1].text)
        self.module.me.bot.send_photo.side_effect = None
        self.module.Misc.get_qrcode.side_effect = ValueError('broken QR')
        cb = await self.click('share:' + uid, state)
        self.assertTrue(cb.message.replies[-1].text.startswith('Скидка для друзей\n\n&lt;title&gt;'))
        self.assertIn(self.cls.link('OfferSID01'), cb.message.replies[-1].text)
        for status in ('draft', 'paused', 'archived'):
            self.offers[uid]['status'] = status
            self.module.Misc.get_qrcode.reset_mock()
            cb = await self.click('share:' + uid, state)
            self.assertEqual(cb.message.replies[-1].text, 'Офер сейчас недоступен для приглашения.')
            self.module.Misc.get_qrcode.assert_not_awaited()

    async def test_share_buttons_follow_own_enrollment_after_reopening(self):
        _, uid = await self.new()
        offer = self.offers[uid]
        offer['status'] = 'active'
        for profile, sid, expected in (
                (self.profile, None, ['Для друзей', 'Для рефералов']),
                (dict(uuid='visitor'), None, ['Для друзей']),
                (dict(uuid='referrer'), 'Referrer01', ['Для друзей', 'Для рефералов'])):
            offer['viewer_referrer_sid'] = sid
            for recipient in (None, 'Another001'):
                message = FakeMessage()
                await self.cls.open(message, FakeState(), profile, offer['offer_sid'], recipient_sid=recipient)
                buttons = [b for row in message.replies[-1].reply_markup.inline_keyboard for b in row]
                share = [b.text for b in buttons if b.text in ('Для друзей', 'Для рефералов')]
                self.assertEqual(share, expected)
                if profile != self.profile:
                    self.assertLess(next(i for i,b in enumerate(buttons) if getattr(b,'callback_data','').startswith('svc:trust:')),
                                    next(i for i,b in enumerate(buttons) if b.text == 'Для друзей'))

    async def test_personal_and_invite_links_require_role_and_bank(self):
        state, uid = await self.new()
        offer = self.offers[uid]
        offer.update(status='active', owner=dict(uuid='owner-uuid', first_name='Owner'))
        self.module.Misc.get_qrcode = mock.AsyncMock()
        state = FakeState()
        forged = await self.click('personal:' + uid, state)
        self.assertFalse(state.data)
        self.assertIn('недоступна', forged.message.replies[-1].text)
        self.module.Misc.get_qrcode.assert_not_awaited()
        denied_invite = await self.click('invite:' + uid, FakeState())
        self.assertIn('Только исполнитель', denied_invite.message.replies[-1].text)
        self.module.Misc.get_qrcode.assert_not_awaited()
        offer['viewer_referrer_sid'] = 'friend0001'
        forged_enrolled = await self.click('invite:' + uid, FakeState())
        self.assertIn('Только исполнитель', forged_enrolled.message.replies[-1].text)
        self.module.Misc.get_qrcode.assert_not_awaited()
        with mock.patch.object(self.module.Misc, 'get_bank_details', mock.AsyncMock(return_value='')):
            missing = await self.click('personal:' + uid, FakeState())
        self.assertTrue(missing.message.replies[-1].reply_markup)
        self.module.Misc.get_qrcode.assert_not_awaited()
        with mock.patch.object(self.module.Misc, 'get_bank_details', mock.AsyncMock(return_value='bank')):
            qr = BytesIO(b'personal image'); qr.name = 'qr.jpg'
            self.module.Misc.get_qrcode.return_value = qr
            await self.click('personal:' + uid, FakeState())
        self.assertIn('svcp-OfferSID01-friend0001', self.module.Misc.get_qrcode.call_args.args[1])
        self.assertIn('Аванс при бронировании получит', self.module.me.bot.send_photo.call_args.kwargs['caption'])
        self.module.me.bot.send_photo.side_effect = RuntimeError('offline')
        with mock.patch.object(self.module.Misc, 'get_bank_details', mock.AsyncMock(return_value='bank')):
            fallback = await self.click('personal:' + uid, FakeState())
        self.assertIn('Аванс при бронировании получит', fallback.message.replies[-1].text)
        self.module.me.bot.send_photo.side_effect = None
        self.module.Misc.get_qrcode.reset_mock()
        offer['owner'] = self.profile
        owner = await self.click('invite:' + uid, FakeState())
        self.assertIn('подключения рефереров', self.module.me.bot.send_photo.call_args.kwargs['caption'].lower())
        self.assertNotIn('Аванс при бронировании получит', self.module.me.bot.send_photo.call_args.kwargs['caption'])
        self.assertIn('svce-OfferSID01', self.module.Misc.get_qrcode.call_args.args[1])
        with mock.patch.object(self.cls, 'request', mock.AsyncMock(return_value=(404, {}))):
            cb = await self.click('share:' + uid, state)
            self.assertEqual(cb.message.replies[-1].text, 'Офер сейчас недоступен для приглашения.')

    async def test_owner_service_card_scopes_booking_list_to_offer(self):
        state, uid = await self.new()
        self.offers[uid].update(status='active', owner=self.profile)
        owner_message = FakeMessage()
        await self.cls.show(owner_message, self.profile, self.offers[uid])
        owner_buttons = [button for row in owner_message.replies[-1].reply_markup.inline_keyboard for button in row]
        expected = 'sb:list:i:a:0:' + self.offers[uid]['offer_sid']
        self.assertIn(expected, [getattr(button, 'callback_data', None) for button in owner_buttons])
        visitor_message = FakeMessage()
        await self.cls.show(visitor_message, dict(uuid='visitor'), self.offers[uid])
        self.assertNotIn(expected, [getattr(button, 'callback_data', None) for row in visitor_message.replies[-1].reply_markup.inline_keyboard
                                    for button in row])

    async def test_participant_map_requires_owner_or_current_confirmed_booking(self):
        _, uid = await self.new()
        offer = self.offers[uid]
        offer.update(status='paused', owner=dict(uuid='owner-uuid', first_name='Owner'))
        map_path = self.module.settings.FRONTEND_HOST.rstrip('/') + '/offer/?service=on&participants=on&offer_sid=' + uid
        owner_message = FakeMessage()
        await self.cls.show(owner_message, dict(uuid='owner-uuid'), offer)
        owner_buttons = [button for row in owner_message.replies[-1].reply_markup.inline_keyboard for button in row]
        self.assertIn(map_path, [getattr(button, 'redirect_path', None) for button in owner_buttons])
        self.assertEqual(sum(button.text == 'Карта участников' for button in owner_buttons), 1)

        offer['status'] = 'archived'
        archived_owner = FakeMessage()
        await self.cls.show(archived_owner, dict(uuid='owner-uuid'), offer)
        archived_buttons = [button for row in archived_owner.replies[-1].reply_markup.inline_keyboard for button in row]
        archived_map = next(button for button in archived_buttons if button.text == 'Карта участников')
        self.assertEqual(archived_map.redirect_path, map_path, 'archived owner retains participant map')
        offer['status'] = 'paused'

        visitor = dict(uuid='visitor-uuid')
        self.booking_active = [dict(id=81, status='confirmed')]
        visitor_message = FakeMessage()
        await self.cls.show(visitor_message, visitor, offer)
        visitor_buttons = [button for row in visitor_message.replies[-1].reply_markup.inline_keyboard for button in row]
        self.assertIn(map_path, [getattr(button, 'redirect_path', None) for button in visitor_buttons])
        self.assertEqual(sum(button.text == 'Карта участников' for button in visitor_buttons), 1)
        self.assertTrue(any(path == '/api/service/booking' and params['offer_sid'] == uid
                            for path, method, params in self.calls if method == 'get'))

        offer['status'] = 'active'
        self.booking_active = [dict(id=83, status='confirmed')]
        self.calls.clear()
        active_message = FakeMessage()
        await self.cls.show(active_message, visitor, offer, recipient_sid='payee-only')
        active_buttons = [button for row in active_message.replies[-1].reply_markup.inline_keyboard for button in row]
        self.assertIn(map_path, [getattr(button, 'redirect_path', None) for button in active_buttons])
        self.assertEqual(sum(button.text == 'Карта участников' for button in active_buttons), 1)
        self.assertEqual(len([call for call in self.calls if call[0] == '/api/service/booking']), 1,
                         'active service card reuses its current booking lookup')

        offer['status'] = 'paused'
        self.booking_active = []
        self.booking_history = [dict(id=82, status='completed')]
        offer['viewer_referrer_sid'] = 'referrer-sid'
        outsider_message = FakeMessage()
        await self.cls.show(outsider_message, dict(uuid='outsider-uuid'), offer)
        outsider_buttons = [button for row in outsider_message.replies[-1].reply_markup.inline_keyboard for button in row]
        self.assertNotIn(map_path, [getattr(button, 'redirect_path', None) for button in outsider_buttons])
        self.assertEqual(sum(button.text == 'Карта' for button in outsider_buttons), 0)

        offer['status'] = 'draft'
        draft_message = FakeMessage()
        await self.cls.show(draft_message, dict(uuid='draft-viewer'), offer)
        draft_buttons = [button for row in draft_message.replies[-1].reply_markup.inline_keyboard for button in row]
        self.assertFalse(any(button.text in ('Карта', 'Карта участников') for button in draft_buttons))

        self.booking_lookup_failure = True
        failed_message = FakeMessage()
        await self.cls.show(failed_message, dict(uuid='failed-uuid'), offer)
        failed_buttons = [button for row in failed_message.replies[-1].reply_markup.inline_keyboard for button in row]
        self.assertNotIn(map_path, [getattr(button, 'redirect_path', None) for button in failed_buttons])
        self.assertEqual(sum(button.text == 'Карта' for button in failed_buttons), 0)

        offer['status'] = 'active'
        self.booking_lookup_failure = True
        failed_active_message = FakeMessage()
        await self.cls.show(failed_active_message, dict(uuid='failed-active-uuid'), offer)
        failed_active_buttons = [button for row in failed_active_message.replies[-1].reply_markup.inline_keyboard for button in row]
        self.assertEqual(sum(button.text == 'Карта' for button in failed_active_buttons), 1)
        fallback_map = next(button for button in failed_active_buttons if button.text == 'Карта')
        self.assertEqual(fallback_map.redirect_path,
                         'https://doverabot.ru/offer/?service=on&offer_sid=' + uid,
                         'active offers retain their map when participant lookup fails')


if __name__ == '__main__':
    unittest.main()
