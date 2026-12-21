import sys
import html
import re
import types
import unittest
from unittest import mock
from uuid import uuid4
from bot_test_harness import FakeMessage, FakeState, FakeCallback, install_dependency_stubs, import_fresh


class BookingTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        install_dependency_stubs()
        sys.modules['common'].Misc.LOCATION_INPUT_INSTRUCTION = 'location'
        sys.modules['aiogram.types'].InputMediaPhoto = types.SimpleNamespace
        sys.modules['aiogram.types'].InputMediaVideo = types.SimpleNamespace
        import_fresh('handler_universal_offer')
        self.module = import_fresh('handler_service_booking')
        self.cls = self.module.ServiceBooking
        self.module.Misc.make_launch_button = lambda **kwargs: types.SimpleNamespace(**kwargs)
        self.profile = dict(uuid=str(uuid4()), first_name='Client')
        self.booking = dict(id=7, role='requester', status='awaiting_payment', title='Title <test>',
                            offer_sid='OfferSID01', amount_suggested='120.50',
                            recipient_payment_info_snapshot='bank', owner=dict(uuid=str(uuid4()), first_name='Master'),
                            requester=self.profile)
        self.module.UniversalOffer.actor = mock.AsyncMock(return_value=self.profile)
        self.cls.request = mock.AsyncMock(return_value=(200, dict(booking=self.booking)))

    async def test_three_participants_confirmation_failure_isolation_and_chat_dedup(self):
        self.booking['requester'].update(tg_data=[dict(tg_uid=55)])
        self.booking['owner'].update(tg_data=[dict(tg_uid=66)])
        payee = dict(uuid=str(uuid4()), first_name='Recipient', tg_data=[dict(tg_uid=77)])
        event = dict(id=10, kind='confirm', actor_id=3, payload={})
        self.booking.update(recipient=payee, status='confirmed', notifications=[event])
        send = mock.AsyncMock(return_value=types.SimpleNamespace(message_id=100))
        self.module.me.bot = types.SimpleNamespace(send_message=send)
        self.assertTrue(await self.cls.notify(payee, self.booking, origin='r:a:0:-'))
        self.assertEqual([c.kwargs['chat_id'] for c in send.call_args_list], [55, 66, 77])
        for call in send.call_args_list:
            buttons = [b for row in call.kwargs['reply_markup'].inline_keyboard for b in row]
            labels = {b.text for b in buttons}
            self.assertEqual('Услуга оказана' in labels, call.kwargs['chat_id'] == 66)
            self.assertEqual('Отменить бронь' in labels, call.kwargs['chat_id'] != 77)
            self.assertEqual('К списку заявок' in labels, call.kwargs['chat_id'] == 77)
        self.assertEqual(set(event['payload']['delivered']), {'55', '66', '77'})
        send.reset_mock()
        self.assertTrue(await self.cls.notify(payee, self.booking))
        send.assert_not_awaited()
        for failure in ('send', 'ack'):
            event['payload'] = {}
            send.reset_mock()
            send.side_effect = [RuntimeError('offline'), types.SimpleNamespace(message_id=100),
                                types.SimpleNamespace(message_id=101)] if failure == 'send' else None
            self.cls.request.side_effect = [(500, {}), (200, {}), (200, {})] if failure == 'ack' else None
            self.assertFalse(await self.cls.notify(payee, self.booking))
            self.assertEqual(send.await_count, 3)
            self.assertEqual(set(event['payload']['delivered']), {'66', '77'})
        self.cls.request.side_effect = None
        send.side_effect = None
        send.reset_mock()
        event['payload'] = {}
        payee['tg_data'] = [dict(tg_uid=66)]
        self.assertTrue(await self.cls.notify(payee, self.booking))
        self.assertEqual(send.await_count, 2)

    async def test_personal_request_notifies_owner_and_confirmation_has_no_actor_duplicate(self):
        self.booking.update(status='awaiting_approval')
        self.cls.notify = mock.AsyncMock(return_value=True)
        self.cls.show = mock.AsyncMock()
        callback = FakeCallback('sb:newp:' + self.booking['offer_sid'] + ':friend0001')
        await self.module.booking_callback(callback, FakeState())
        self.cls.notify.assert_awaited_once_with(self.profile, self.booking)
        self.cls.notify.reset_mock()
        self.cls.show.reset_mock()
        self.booking.update(status='confirmed')
        callback = FakeCallback('sb:confirm:7:9|r:a:0:-')
        await self.module.booking_callback(callback, FakeState())
        self.cls.notify.assert_awaited_once_with(self.profile, self.booking, origin='r:a:0:-')
        self.cls.show.assert_not_awaited()
        self.assertFalse(callback.message.replies)

    async def test_api_denial_is_plain_text_and_skips_notifications(self):
        self.cls.notify = mock.AsyncMock()
        denial = dict(message='Бронирование недоступно: <&> установил(а) вам недоверие.')
        for callback_data, responses in (
                ('sb:new:OfferSID01', [(400, denial)]),
                ('sb:newp:OfferSID01:friend0001', [(400, denial)]),
                ('sb:approve:7', [(200, dict(booking=self.booking)), (400, denial)])):
            with self.subTest(callback_data=callback_data):
                self.cls.request = mock.AsyncMock(side_effect=responses)
                self.cls.notify.reset_mock()
                self.cls.select = mock.AsyncMock()
                self.cls.payment = mock.AsyncMock()
                self.cls.show = mock.AsyncMock()
                callback = FakeCallback(callback_data)
                await self.module.booking_callback(callback, FakeState())
                self.assertEqual(callback.message.replies[-1].text, denial['message'])
                self.assertIsNone(callback.message.replies[-1].kwargs['parse_mode'])
                self.cls.notify.assert_not_awaited()
                self.cls.select.assert_not_awaited()
                self.cls.payment.assert_not_awaited()
                self.cls.show.assert_not_awaited()

    async def test_recipient_trust_on_short_long_replacement_and_owner_evidence(self):
        payee = dict(uuid='frozen-payee', first_name='Payee <&>')
        self.booking.update(recipient=payee, advance_terms=dict(text='Frozen <terms> & conditions'),
                            notifications=[dict(kind='approve')])
        def trust(markup, label, target, viewer):
            button = next(b for row in markup.inline_keyboard for b in row if b.text == label)
            self.assertIn('user_trusts=' + target, button.redirect_path)
            self.assertIn('viewer_uuid=' + viewer, button.redirect_path)
        for bank in ('short bank', 'bank ' * 1000):
            self.booking['recipient_payment_info_snapshot'] = bank
            message = FakeMessage()
            await self.cls.payment(message, self.booking)
            for prompt in (message.replies[0], message.replies[-1]):
                trust(prompt.reply_markup, 'Доверия получателя', payee['uuid'], self.profile['uuid'])
            self.assertIn('Payee &lt;&amp;&gt;', message.replies[0].text)
            self.assertIn('Frozen &lt;terms&gt; &amp; conditions', message.replies[-1].text)
        self.booking.update(status='payment_proof_submitted', proof=dict(id=9, file_id='saved', file_type='document'))
        callback = FakeCallback('sb:proof:7')
        await self.module.booking_callback(callback, FakeState())
        trust(callback.message.replies[-1].reply_markup, 'Доверия получателя', payee['uuid'], self.profile['uuid'])
        send = mock.AsyncMock(return_value=types.SimpleNamespace(message_id=100))
        self.module.me.bot = types.SimpleNamespace(send_document=send)
        self.booking['role'] = 'owner'
        await self.cls.show(FakeMessage(), self.booking['owner'], self.booking)
        trust(send.call_args.kwargs['reply_markup'], 'Доверия клиента', self.profile['uuid'], self.booking['owner']['uuid'])
        labels = {b.text for row in send.call_args.kwargs['reply_markup'].inline_keyboard for b in row}
        self.assertNotIn('Подтвердить платёж и бронь', labels)
        await self.cls.evidence(77, self.booking, self.booking['proof'], role='recipient', viewer=payee)
        labels = {b.text for row in send.call_args.kwargs['reply_markup'].inline_keyboard for b in row}
        self.assertIn('Подтвердить платёж и бронь', labels)
        self.assertNotIn('Доверия клиента', labels)

    async def test_cancel_notification_identifies_actor_and_conditional_manual_refund(self):
        self.booking['requester'].update(tg_data=[dict(tg_uid=55)])
        self.booking['owner'].update(tg_data=[dict(tg_uid=66)])
        self.booking.update(status='cancelled', recipient=dict(uuid='payee', first_name='Payee', tg_data=[dict(tg_uid=77)]))
        send = mock.AsyncMock(return_value=types.SimpleNamespace(message_id=100))
        self.module.me.bot = types.SimpleNamespace(send_message=send)
        for role, expected in (('owner', 'Отменил исполнитель'), ('requester', 'Отменил клиент')):
            self.booking['notifications'] = [dict(id=11, kind='cancel', actor_id=1, payload=dict(role=role))]
            send.reset_mock()
            self.assertTrue(await self.cls.notify(self.profile, self.booking))
            self.assertEqual(send.await_count, 3)
            for call in send.call_args_list:
                text = call.kwargs['text']
                self.assertIn(expected, text)
                self.assertIn('Если аванс перечислен', text)
                self.assertIn('Payee', text)
                self.assertNotIn('возвращён', text)
                self.assertNotIn('возвращен', text)
            owner_buttons = [b for row in send.call_args_list[1].kwargs['reply_markup'].inline_keyboard for b in row]
            trust = next(b for b in owner_buttons if b.text == 'Доверия клиента')
            self.assertIn('viewer_uuid=' + self.booking['owner']['uuid'], trust.redirect_path)

    async def test_select_switch_and_confirmed_preserve_context(self):
        state, message = FakeState(), FakeMessage()
        await self.cls.select(message, state, self.profile, self.booking)
        self.assertEqual(state.data['booking_id'], 7)
        self.assertFalse(message.replies)
        self.booking['id'] = 8
        await self.cls.select(message, state, self.profile, self.booking)
        self.assertEqual(state.data['booking_id'], 8)
        self.booking.update(id=9, status='confirmed')
        await self.cls.select(message, state, self.profile, self.booking)
        self.assertEqual(state.data['booking_id'], 8)
        other = FakeState()
        self.assertFalse(other.data)

    async def test_callback_uses_button_identity_and_snapshot(self):
        callback = FakeCallback('sb:open:7')
        state = FakeState()
        await self.module.booking_callback(callback, state)
        self.cls.request.assert_awaited_once_with(self.profile, booking_id='7')
        text = callback.message.replies[-1].text
        self.assertIn('120.50', text)
        self.assertIn('Затем пришлите сюда скрин', text)
        self.assertEqual(len(callback.message.replies), 1)
        self.assertEqual([b.text for row in callback.message.replies[-1].reply_markup.inline_keyboard for b in row],
                         ['Доверия получателя', 'Назад к оферу'])
        self.assertIn('Title &lt;test&gt;', text)
        self.assertEqual(state.data['booking_id'], 7)
        self.cls.request.return_value = (403, dict(message='Нет доступа'))
        state = FakeState()
        await self.module.booking_callback(FakeCallback('sb:open:7'), state)
        self.assertFalse(state.data)


    async def test_personal_create_callback_keeps_its_own_referrer(self):
        for suffix in ('', ':', ':bad', ':é123456789'):
            self.cls.request.reset_mock()
            await self.module.booking_callback(FakeCallback('sb:newp:' + str(uuid4()) + suffix), FakeState())
            self.cls.request.assert_not_awaited()
        for sid in ('friend0001', 'friend0002'):
            uid = 'OfferSID01'
            callback = FakeCallback('sb:newp:' + uid + ':' + sid)
            self.assertLessEqual(len(callback.data.encode()), 64)
            await self.module.booking_callback(callback, FakeState({'recommender_sid': 'unrelated1'}))
        self.cls.request.assert_awaited_with(self.profile, 'post', offer_sid=uid, recipient_sid=sid)

    async def test_legacy_booking_callbacks_never_create(self):
        for action in ('new', 'newp'):
            for identity in (str(uuid4()), 'A' * 22, 'invalid'):
                self.cls.request.reset_mock()
                state = FakeState({'booking_id': 7})
                callback = FakeCallback('sb:' + action + ':' + identity + (':friend0001' if action == 'newp' else ''))
                await self.module.booking_callback(callback, state)
                self.cls.request.assert_not_awaited()
                self.assertFalse(state.data)
                self.assertIn('Откройте офер заново', callback.message.replies[-1].text)

    async def test_approval_card_and_waiting_card_have_role_correct_actions(self):
        self.booking.update(status='awaiting_approval', role='owner',
                            owner=dict(uuid='owner-uuid', first_name='Master'),
                            requester=dict(uuid='client-uuid', first_name='Client'))
        buttons = [b for row in self.cls.card_rows(self.booking, viewer=self.booking['owner']) for b in row]
        self.assertEqual({'Написать', 'Отклонить', 'Доверия клиента', 'Разрешить', 'К оферу'},
                         {b.text for b in buttons})
        trust = next(b for b in buttons if b.text == 'Доверия клиента')
        self.assertIn('user_trusts=client-uuid', trust.redirect_path)
        self.assertIn('viewer_uuid=owner-uuid', trust.redirect_path)
        self.booking.update(status='awaiting_approval', role='requester')
        message = FakeMessage()
        await self.cls.show(message, self.profile, self.booking)
        self.assertIn('Ожидает разрешения исполнителя', message.replies[-1].text)
        self.assertNotIn('переведите аванс', message.replies[-1].text)
        self.assertEqual({'Связаться', 'Отменить заявку', 'К оферу'},
                         {b.text for row in message.replies[-1].reply_markup.inline_keyboard for b in row})

    async def test_created_notification_includes_request_details_and_ack_target(self):
        self.booking.update(role='requester', status='awaiting_approval', owner=dict(
            uuid='owner-uuid', first_name='Master', user_id=2, tg_data=[dict(tg_uid=55)]),
            requester=dict(uuid='client-uuid', first_name='Client', user_id=1),
            notifications=[dict(id=10, kind='created', actor_id=1, payload={}, media=None)])
        self.module.me.bot = types.SimpleNamespace(send_message=mock.AsyncMock(
            return_value=types.SimpleNamespace(message_id=100)))
        self.cls.request = mock.AsyncMock(return_value=(200, {}))
        self.assertTrue(await self.cls.notify(self.profile, self.booking))
        sent = self.module.me.bot.send_message.call_args.kwargs
        self.assertIn('Клиент: Client', sent['text'])
        self.assertIn('Аванс: 120.50 ₽', sent['text'])
        self.assertEqual(self.cls.request.call_args.args[0]['uuid'], 'owner-uuid')

    async def test_approval_notification_opens_payment_flow(self):
        self.booking.update(status='awaiting_payment', owner=dict(uuid='owner-uuid', first_name='Master'),
                            requester=dict(uuid='client-uuid', first_name='Client', user_id=1,
                                           tg_data=[dict(tg_uid=55)]),
                            notifications=[dict(id=11, kind='approve', actor_id=2, payload={}, media=None)])
        self.module.me.bot = types.SimpleNamespace(send_message=mock.AsyncMock(
            return_value=types.SimpleNamespace(message_id=101)))
        self.cls.request = mock.AsyncMock(return_value=(200, {}))
        self.assertTrue(await self.cls.notify(self.booking['owner'], self.booking))
        sent = self.module.me.bot.send_message.call_args.kwargs
        self.assertIn('Исполнитель разрешил бронирование', sent['text'])
        self.assertEqual([b.text for row in sent['reply_markup'].inline_keyboard for b in row],
                         ['Перейти к оплате', 'К оферу'])

    async def test_legacy_booking_callbacks_never_create(self):
        for action in ('new', 'newp'):
            for identity in (str(uuid4()), 'A' * 22, 'invalid'):
                self.cls.request.reset_mock()
                state = FakeState({'booking_id': 7})
                callback = FakeCallback('sb:' + action + ':' + identity + (':friend0001' if action == 'newp' else ''))
                await self.module.booking_callback(callback, state)
                self.cls.request.assert_not_awaited()
                self.assertFalse(state.data)
                self.assertIn('Откройте офер заново', callback.message.replies[-1].text)

    async def test_approval_card_and_waiting_card_have_role_correct_actions(self):
        self.booking.update(status='awaiting_approval', role='owner',
                            owner=dict(uuid='owner-uuid', first_name='Master'),
                            requester=dict(uuid='client-uuid', first_name='Client'))
        buttons = [b for row in self.cls.card_rows(self.booking, viewer=self.booking['owner']) for b in row]
        self.assertEqual({'Написать', 'Отклонить', 'Доверия клиента', 'Разрешить', 'К оферу'},
                         {b.text for b in buttons})
        trust = next(b for b in buttons if b.text == 'Доверия клиента')
        self.assertIn('user_trusts=client-uuid', trust.redirect_path)
        self.assertIn('viewer_uuid=owner-uuid', trust.redirect_path)
        self.booking.update(status='awaiting_approval', role='requester')
        message = FakeMessage()
        await self.cls.show(message, self.profile, self.booking)
        self.assertIn('Ожидает разрешения исполнителя', message.replies[-1].text)
        self.assertNotIn('переведите аванс', message.replies[-1].text)
        self.assertEqual({'Связаться', 'Отменить заявку', 'К оферу'},
                         {b.text for row in message.replies[-1].reply_markup.inline_keyboard for b in row})

    async def test_created_notification_includes_request_details_and_ack_target(self):
        self.booking.update(role='requester', status='awaiting_approval', owner=dict(
            uuid='owner-uuid', first_name='Master', user_id=2, tg_data=[dict(tg_uid=55)]),
            requester=dict(uuid='client-uuid', first_name='Client', user_id=1),
            notifications=[dict(id=10, kind='created', actor_id=1, payload={}, media=None)])
        self.module.me.bot = types.SimpleNamespace(send_message=mock.AsyncMock(
            return_value=types.SimpleNamespace(message_id=100)))
        self.cls.request = mock.AsyncMock(return_value=(200, {}))
        self.assertTrue(await self.cls.notify(self.profile, self.booking))
        sent = self.module.me.bot.send_message.call_args.kwargs
        self.assertIn('Клиент: Client', sent['text'])
        self.assertIn('Аванс: 120.50 ₽', sent['text'])
        self.assertEqual(self.cls.request.call_args.args[0]['uuid'], 'owner-uuid')

    async def test_unselected_forwarded_media_passes_through(self):
        class SkipHandler(Exception):
            pass

        message = FakeMessage()
        message.forward_origin = types.SimpleNamespace(type='hidden_user')
        with mock.patch.dict(sys.modules, {
            'aiogram.dispatcher.event.bases': types.SimpleNamespace(SkipHandler=SkipHandler)
        }):
            with self.assertRaises(SkipHandler):
                await self.module.unselected_proof(message)
        self.assertEqual(message.replies, [])

        message.forward_origin = None
        await self.module.unselected_proof(message)
        self.assertIn('Бронировать', message.replies[-1].text)

    async def test_selected_media_and_missing_context(self):
        state = FakeState(dict(booking_id=7, booking_actor=self.profile['uuid']))
        message = FakeMessage()
        message.forward_origin = types.SimpleNamespace(type='hidden_user')
        message.photo = [types.SimpleNamespace(file_id='saved-file')]
        await self.module.booking_proof(message, state)
        self.assertEqual(self.cls.request.call_args.kwargs['booking_id'], 7)
        self.assertEqual(self.cls.request.call_args.kwargs['media']['file_id'], 'saved-file')
        self.cls.request.reset_mock()
        await self.module.booking_proof(message, FakeState())
        self.cls.request.assert_not_called()
        message.photo = None
        await self.cls.select(message, state, self.profile, self.booking)
        await self.module.booking_proof(message, state)
        self.assertIn('фотографией или файлом', message.replies[-1].text)


    async def test_evidence_reopen_delivery_failure_and_retry(self):
        self.booking['requester']['user_id'] = 2
        self.booking['owner']['tg_data'] = [dict(tg_uid=55)]
        proof = dict(id=9, file_id='saved', file_type='document')
        event = dict(id=9, kind='proof', actor_id=2, payload={}, media=dict(file_id='saved', file_type='document'))
        self.booking.update(proof=proof, notifications=[event], status='payment_proof_submitted')
        self.module.me.bot = types.SimpleNamespace(send_document=mock.AsyncMock(side_effect=RuntimeError('offline')))
        self.assertFalse(await self.cls.notify(self.profile, self.booking))
        self.assertEqual(self.booking['status'], 'payment_proof_submitted')
        self.module.me.bot.send_document = mock.AsyncMock(return_value=types.SimpleNamespace(message_id=100))
        self.assertTrue(await self.cls.notify(self.profile, self.booking))
        self.assertEqual(self.module.me.bot.send_document.call_args.kwargs['document'], 'saved')
        self.cls.request.assert_awaited_with(self.booking['owner'], 'put', booking_id=7, action='delivered', event_id=9, chat_id=55, message_id=100)
        self.assertEqual(event['payload']['delivered'], {'55': 100})
        self.module.me.bot.send_document.reset_mock()
        self.assertTrue(await self.cls.notify(self.profile, self.booking))
        self.module.me.bot.send_document.assert_not_called()
        await self.cls.evidence(55, self.booking, proof, owner=True)
        buttons = self.module.me.bot.send_document.call_args.kwargs['reply_markup'].inline_keyboard
        callbacks = [getattr(button, 'callback_data', None) for row in buttons for button in row]
        self.assertIn('sb:confirm:7:9', callbacks)

    async def test_stale_confirmation_opens_current_proof(self):
        payload = self.booking['offer_sid']
        self.booking.update(role='owner', status='confirmed')
        callback, state = FakeCallback('sb:confirm:7:4|i:a:0:' + payload), FakeState()
        self.cls.request.side_effect = [(200, dict(booking=self.booking)),
            (409, dict(message='Скрин изменился', booking=self.booking))]
        await self.module.booking_callback(callback, state)
        self.assertIn('Скрин изменился', callback.message.replies[0].text)
        self.assertIn('Title &lt;test&gt;', callback.message.replies[-1].text)
        buttons = [button.callback_data for row in callback.message.replies[-1].reply_markup.inline_keyboard
                   for button in row if getattr(button, 'callback_data', None)]
        self.assertIn('sb:list:i:a:0:' + payload, buttons)
        self.assertFalse(state.data)


    async def test_cancel_confirmation_and_back_do_not_mutate(self):
        state = FakeState(dict(booking_id=8))
        self.booking['status'] = 'payment_proof_submitted'
        callback = FakeCallback('sb:cancel:7')
        await self.module.booking_callback(callback, state)
        self.assertIn('он остаётся получателю', callback.message.replies[-1].text)
        self.assertEqual(self.cls.request.await_count, 1)
        await self.module.booking_callback(FakeCallback('sb:back:7'), state)
        self.assertFalse(state.data)
        self.assertTrue(all(call.args == (self.profile,) for call in self.cls.request.call_args_list))

    async def test_list_pages_filters_and_return_survive_empty_fsm(self):
        self.booking.update(participant={'first_name': 'Client'}, status='confirmed')
        self.cls.request.return_value = (200, dict(bookings=[self.booking], total=12, has_next=True))
        callback = FakeCallback('sb:list:i:h:1:-')
        await self.module.booking_callback(callback, FakeState())
        self.cls.request.assert_awaited_with(self.profile, direction='incoming', history='history', page=1)
        buttons = [b for row in callback.message.replies[-1].reply_markup.inline_keyboard for b in row]
        self.assertIn('sb:list:i:h:2:-', [b.callback_data for b in buttons])
        self.assertIn('sb:open:7|i:h:1:-', [b.callback_data for b in buttons])
        self.cls.request.return_value = (200, dict(booking=self.booking))
        callback = FakeCallback('sb:open:7|i:h:1:-')
        await self.module.booking_callback(callback, FakeState())
        buttons = [b for row in callback.message.replies[-1].reply_markup.inline_keyboard for b in row]
        self.assertIn('sb:list:i:h:1:-', [b.callback_data for b in buttons])
        self.assertTrue(all(len(b.callback_data.encode()) <= 64 for b in buttons if b.callback_data))

    async def test_long_bank_is_not_lost_and_evidence_fits_caption(self):
        self.booking['recipient_payment_info_snapshot'] = '💳<&' * 3000
        message = FakeMessage()
        await self.cls.show(message, self.profile, self.booking)
        self.assertEqual(''.join(r.text for r in message.replies[1:-1]), self.booking['recipient_payment_info_snapshot'])
        self.booking['title'] = '<&💳' * 85
        self.booking['requester']['first_name'] = '<&💳' * 100
        self.module.me.bot = types.SimpleNamespace(send_photo=mock.AsyncMock())
        await self.cls.evidence(55, self.booking, dict(id=1, file_id='saved', file_type='photo'), owner=True)
        caption = self.module.me.bot.send_photo.call_args.kwargs['caption']
        visible = html.unescape(re.sub(r'<[^>]*>', '', caption))
        self.assertLessEqual(len(visible.encode('utf-16-le')) // 2, 1024)
        self.assertEqual(caption.count('<a href='), 3)
        self.assertEqual(caption.count('</a>'), 3)
        self.assertIn('120.50 ₽', visible)

    async def test_contact_reuses_existing_handler_for_other_participant(self):
        from unittest.mock import patch
        callback, state = FakeCallback('sb:contact:7'), FakeState(dict(booking_id=7))
        callback.model_copy = lambda update: types.SimpleNamespace(**update)
        handler = mock.AsyncMock()
        keyboard = types.SimpleNamespace(SEND_MESSAGE='send', SEP=':')
        with patch.dict(sys.modules, handler_callbacks=types.SimpleNamespace(cbq_send_message=handler)), \
             patch.object(sys.modules['common'], 'KeyboardType', keyboard, create=True), \
             patch.object(sys.modules['common'].Misc, 'CALLBACK_DATA_UUID_TEMPLATE', '%(keyboard_type)s:%(uuid)s:', create=True):
            await self.module.booking_callback(callback, state)
        self.assertFalse(state.data)
        self.assertIn(str(self.booking['owner']['uuid']), handler.call_args.args[0].data)

    async def test_draft_stale_cancel_resumes_without_mutation(self):
        for action in ('cancel', 'cancel_yes'):
            callback, state = FakeCallback('sb:' + action + ':7'), FakeState({'booking_id': 8})
            self.cls.request.reset_mock()
            await self.module.booking_callback(callback, state)
            self.cls.request.assert_awaited_once_with(self.profile, booking_id='7')
            self.assertEqual(state.data['booking_id'], 7)
            self.assertEqual(len(callback.message.replies), 1)
            self.assertIn('Для бронирования', callback.message.replies[0].text)

    async def test_approved_payment_selects_fsm_but_cancel_dialog_is_reachable(self):
        self.booking.update(status='awaiting_payment', notifications=[dict(kind='approve', id=2, payload={})])
        state = FakeState()
        await self.module.booking_callback(FakeCallback('sb:open:7'), state)
        self.assertEqual(state.data['booking_id'], 7)
        labels = [b.text for row in state.message.replies[-1].reply_markup.inline_keyboard for b in row] if getattr(state, 'message', None) else []
        self.cls.request.reset_mock()
        cancel = FakeCallback('sb:cancel:7')
        await self.module.booking_callback(cancel, FakeState())
        self.assertIn('Да, отменить', [b.text for row in cancel.message.replies[-1].reply_markup.inline_keyboard for b in row])
        self.cls.request.assert_awaited_once_with(self.profile, booking_id='7')
        self.booking.update(notifications=[])
        legacy = FakeCallback('sb:cancel:7')
        await self.module.booking_callback(legacy, FakeState())
        self.assertIn('Для бронирования', legacy.message.replies[-1].text)
        self.assertNotIn('Отменить заявку', [b.text for row in legacy.message.replies[-1].reply_markup.inline_keyboard for b in row])

    async def test_recipient_stale_cancel_and_payee_contact_do_not_put(self):
        self.booking.update(role='recipient', status='confirmed', recipient=dict(uuid='payee', first_name='Payee'))
        self.cls.request.reset_mock()
        stale = FakeCallback('sb:cancel_yes:7|r:a:0:-')
        await self.module.booking_callback(stale, FakeState())
        self.cls.request.assert_awaited_once_with(self.profile, booking_id='7')
        self.cls.request.reset_mock()
        contact = FakeCallback('sb:contact_payee:7')
        contact.model_copy = lambda update: types.SimpleNamespace(**update)
        handler = mock.AsyncMock()
        keyboard = types.SimpleNamespace(SEND_MESSAGE='send', SEP=':')
        with mock.patch.dict(sys.modules, handler_callbacks=types.SimpleNamespace(cbq_send_message=handler)), \
             mock.patch.object(sys.modules['common'], 'KeyboardType', keyboard, create=True), \
             mock.patch.object(sys.modules['common'].Misc, 'CALLBACK_DATA_UUID_TEMPLATE', '%(keyboard_type)s:%(uuid)s:', create=True):
            await self.module.booking_callback(contact, FakeState())
        self.assertIn('payee', handler.call_args.args[0].data)
        self.assertFalse(any(call.args and len(call.args) > 1 and call.args[1] == 'put'
                              for call in self.cls.request.await_args_list))

    async def test_proof_result_exits_input_and_replacement_is_explicit(self):
        for file_type in ('photo', 'document'):
            for delivered in (True, False):
                state, message = FakeState(dict(booking_id=7, booking_actor=self.profile['uuid'])), FakeMessage()
                message.photo = [types.SimpleNamespace(file_id='saved')] if file_type == 'photo' else None
                message.document = types.SimpleNamespace(file_id='saved') if file_type == 'document' else None
                self.booking.update(status='payment_proof_submitted', proof={'id': 9})
                with mock.patch.object(self.cls, 'notify', mock.AsyncMock(return_value=delivered)), mock.patch.object(
                    self.cls, 'evidence', mock.AsyncMock()) as evidence:
                    await self.module.booking_proof(message, state)
                    self.assertFalse(state.data)
                    self.assertEqual(len(message.replies), 1)
                    evidence.assert_not_awaited()
                    labels = [b.text for row in message.replies[0].reply_markup.inline_keyboard for b in row]
                    self.assertNotIn('Повторить уведомление', labels)
                    if not delivered:
                        self.assertEqual(message.replies[0].text,
                                         'Заявка сохранена. Не удалось подтвердить доставку уведомления получателю.')
                    await self.module.booking_callback(FakeCallback('sb:open:7'), state)
                    self.assertFalse(state.data)
                    callback = FakeCallback('sb:proof:7')
                    await self.module.booking_callback(callback, state)
                    self.assertEqual(state.data['booking_id'], 7)
                    self.assertIn('Title &lt;test&gt;', callback.message.replies[0].text)
                    await self.module.booking_callback(FakeCallback('sb:back:7'), state)
                    self.assertFalse(state.data)

    async def test_unavailable_new_booking_and_list_clear_selection(self):
        state = FakeState({'booking_id': 7})
        self.cls.request.return_value = (400, {'message': 'Unavailable'})
        await self.module.booking_callback(FakeCallback('sb:new:other-offer'), state)
        self.assertFalse(state.data)
        state = FakeState({'booking_id': 7})
        await self.module.booking_callback(FakeCallback('sb:list:o:a:0:-'), state)
        self.assertFalse(state.data)

    async def test_confirmation_sends_full_client_card_and_suppresses_acknowledged_repeat(self):
        self.booking['requester'].update(user_id=2, tg_data=[dict(tg_uid=55)])
        self.booking['owner'].update(user_id=1, first_name='Executor <&>', tg_data=[dict(tg_uid=66)])
        event = dict(id=10, kind='confirm', actor_id=1, payload={})
        self.booking.update(status='confirmed', proof={'id': 9, 'file_id': 'saved', 'file_type': 'document'},
                            notifications=[event])
        send = mock.AsyncMock(return_value=types.SimpleNamespace(message_id=100))
        self.module.me.bot = types.SimpleNamespace(send_document=send, send_message=mock.AsyncMock())
        self.assertTrue(await self.cls.notify(self.profile, self.booking))
        self.assertEqual(send.await_count, 2)
        self.assertEqual(send.call_args_list[0].kwargs['chat_id'], 55)
        self.assertIn('Title &lt;test&gt;', send.call_args_list[0].kwargs['caption'])
        labels = [b.text for row in send.call_args_list[0].kwargs['reply_markup'].inline_keyboard for b in row]
        self.assertEqual(set(labels), {'Связаться', 'Отменить бронь', 'К оферу'})
        send.reset_mock()
        self.assertTrue(await self.cls.notify(self.profile, self.booking))
        send.assert_not_awaited()
        self.booking['status'] = 'cancelled'
        cancel = dict(id=11, kind='cancel', actor_id=1, payload={})
        self.booking['notifications'].append(cancel)
        self.assertTrue(await self.cls.notify(self.profile, self.booking))
        cancel['payload']['delivered'] = {'55': 100, '66': 100}
        self.module.me.bot.send_message.reset_mock()
        self.assertTrue(await self.cls.notify(self.profile, self.booking))
        self.module.me.bot.send_message.assert_not_awaited()
        self.booking['requester']['tg_data'] = []
        self.assertFalse(await self.cls.notify(self.profile, self.booking))

    async def test_late_proof_result_does_not_claim_active_booking(self):
        self.booking['status'] = 'cancelled'
        for delivered in (True, False):
            message = FakeMessage()
            await self.cls.proof_result(message, self.booking, delivered)
            self.assertIn('Заявка отменена', message.replies[0].text)
            self.assertNotIn('Ждём подтверждения', message.replies[0].text)

    async def test_proof_detail_is_one_media_card_for_both_roles(self):
        self.module.me.bot = types.SimpleNamespace(send_photo=mock.AsyncMock(), send_document=mock.AsyncMock())
        expected = {
            ('requester', 'payment_proof_submitted'): {'Заменить скрин', 'Связаться', 'Отменить заявку', 'К оферу'},
            ('owner', 'payment_proof_submitted'): {'Подтвердить платёж и бронь', 'Доверия клиента', 'Связаться', 'Отменить заявку', 'К оферу'},
            ('requester', 'confirmed'): {'Связаться', 'Отменить бронь', 'К оферу'},
            ('owner', 'confirmed'): {'Услуга оказана', 'Доверия клиента', 'Связаться', 'Отменить бронь', 'К оферу'},
            ('requester', 'cancelled'): {'Связаться', 'К оферу'},
            ('owner', 'cancelled'): {'Доверия клиента', 'Связаться', 'К оферу'},
        }
        for role in ('requester', 'owner'):
            for status in ('payment_proof_submitted', 'confirmed', 'cancelled'):
                for file_type in ('photo', 'document'):
                    self.booking.update(role=role, status=status,
                                       proof={'id': 9, 'file_id': 'saved', 'file_type': file_type})
                    message = FakeMessage()
                    await self.cls.show(message, self.profile, self.booking)
                    self.assertEqual([], message.replies)
                    send = getattr(self.module.me.bot, 'send_' + file_type)
                    send.assert_awaited_once()
                    sent = send.call_args.kwargs
                    labels = {button.text for row in sent['reply_markup'].inline_keyboard for button in row}
                    self.assertEqual(expected[(role, status)], labels)
                    self.assertNotIn('Открыть заявку', labels)
                    self.module.me.bot.send_photo.reset_mock()
                    self.module.me.bot.send_document.reset_mock()

    async def test_media_failure_keeps_owner_actions_and_caption_limit(self):
        self.booking.update(role='owner', status='payment_proof_submitted',
                            title='<&💳' * 100,
                            requester=dict(uuid=str(uuid4()), first_name='<&💳' * 100),
                            proof={'id': 9, 'file_id': 'saved', 'file_type': 'document'})
        self.module.me.bot = types.SimpleNamespace(
            send_document=mock.AsyncMock(side_effect=RuntimeError('offline')))
        message = FakeMessage()
        await self.cls.show(message, self.profile, self.booking)
        self.assertEqual(len(message.replies), 1)
        self.assertIn('Попросите клиента прислать скрин повторно.', message.replies[0].text)
        labels = [button.text for row in message.replies[0].reply_markup.inline_keyboard for button in row]
        self.assertIn('Подтвердить платёж и бронь', labels)
        caption = self.cls.card_caption(self.booking)
        visible = html.unescape(re.sub(r'<[^>]*>', '', caption))
        self.assertLessEqual(len(visible.encode('utf-16-le')) // 2, 1024)
        self.assertEqual(caption.count('<a href='), 3)
        self.assertEqual(caption.count('</a>'), 3)
        self.assertIn('120.50 ₽', visible)

    async def test_confirm_media_failure_falls_back_to_actionable_card_and_acks_fallback(self):
        event = dict(id=10, kind='confirm', actor_id=1, payload={})
        self.booking.update(status='confirmed', requester=dict(self.profile, user_id=2, tg_data=[dict(tg_uid=55)]),
                            owner=dict(self.booking['owner'], user_id=1, tg_data=[dict(tg_uid=66)]),
                            proof={'id': 9, 'file_id': 'saved', 'file_type': 'document'}, notifications=[event])
        send_document = mock.AsyncMock(side_effect=RuntimeError('bad media'))
        send_message = mock.AsyncMock(return_value=types.SimpleNamespace(message_id=201))
        self.module.me.bot = types.SimpleNamespace(send_document=send_document, send_message=send_message)
        self.assertTrue(await self.cls.notify(self.profile, self.booking))
        self.assertEqual(send_message.await_count, 2)
        self.assertEqual(send_message.call_args_list[0].kwargs['chat_id'], 55)
        labels = [button.text for row in send_message.call_args_list[0].kwargs['reply_markup'].inline_keyboard for button in row]
        self.assertEqual(set(labels), {'Связаться', 'Отменить бронь', 'К оферу'})
        self.assertEqual(self.booking['status'], 'confirmed')
        self.cls.request.assert_any_await(self.booking['requester'], 'put', booking_id=7, action='delivered',
                                             event_id=10, chat_id=55, message_id=201)

    async def test_scoped_listing_heading_navigation_and_rejection(self):
        payload = self.booking['offer_sid']
        token = 'i:a:0:' + payload
        self.cls.request.return_value = (200, dict(bookings=[dict(id=7, title='Title', status='confirmed',
            participant=dict(first_name='Client'))], total=6, has_next=True, offer_title='<Offer &>'))
        message = FakeMessage()
        await self.cls.listing(message, self.profile, token)
        self.assertIn('Заявки офера «&lt;Offer &amp;&gt;»', message.replies[-1].text)
        buttons = [button for row in message.replies[-1].reply_markup.inline_keyboard for button in row]
        callbacks = [getattr(button, 'callback_data', None) for button in buttons]
        self.assertIn('sb:list:i:a:1:' + payload, callbacks)
        self.assertIn('svc:open:' + self.booking['offer_sid'], [getattr(button, 'callback_data', None) for button in buttons])
        self.assertNotIn('sb:list:o:a:0:-', callbacks)
        scoped_label = next(button.text for button in buttons if button.callback_data == 'sb:open:7|' + token)
        self.assertTrue(scoped_label.startswith('Client · '))
        self.assertNotIn('Title', scoped_label)
        global_message = FakeMessage()
        await self.cls.listing(global_message, self.profile, 'i:a:0:-')
        global_button = next(button for row in global_message.replies[-1].reply_markup.inline_keyboard
                             for button in row if button.callback_data == 'sb:open:7|i:a:0:-')
        self.assertEqual(global_button.text, 'Title · ' + scoped_label)

        self.cls.request.return_value = (200, dict(bookings=[dict(id=7, title='Title', status='cancelled',
            participant=dict(first_name='Client'))], total=6, has_next=False, offer_title='<Offer &>'))
        history = FakeMessage()
        await self.cls.listing(history, self.profile, 'i:h:1:' + payload)
        history_callbacks = [getattr(button, 'callback_data', None)
                             for row in history.replies[-1].reply_markup.inline_keyboard for button in row]
        self.assertIn('sb:list:i:h:0:' + payload, history_callbacks)
        self.assertIn('sb:open:7|i:h:1:' + payload, history_callbacks)
        self.assertIn('sb:list:i:a:0:' + payload, history_callbacks)
        self.assertIn('sb:list:i:h:0:' + payload, history_callbacks)

        self.cls.request.reset_mock()
        self.booking['status'] = 'confirmed'
        self.cls.request.return_value = (200, dict(booking=self.booking))
        opened = FakeCallback('sb:open:7|' + token)
        await self.module.booking_callback(opened, FakeState())
        callbacks = [getattr(button, 'callback_data', None)
                     for row in opened.message.replies[-1].reply_markup.inline_keyboard for button in row]
        self.assertIn('sb:list:i:a:0:' + payload, callbacks)
        backed = FakeCallback('sb:back:7|' + token)
        await self.module.booking_callback(backed, FakeState())
        self.cls.request.assert_awaited_with(self.profile, booking_id='7')
        callbacks = [getattr(button, 'callback_data', None)
                     for row in backed.message.replies[-1].reply_markup.inline_keyboard for button in row]
        self.assertIn('sb:list:i:a:0:' + payload, callbacks)

        self.cls.request.reset_mock()
        malformed = FakeMessage()
        await self.cls.listing(malformed, self.profile, 'i:a:not-a-page:' + payload)
        self.cls.request.assert_not_awaited()
        self.assertIn('Некорректный список заявок.', malformed.replies[-1].text)
        self.cls.request.return_value = (403, dict(message='Нет доступа'))
        denied = FakeMessage()
        await self.cls.listing(denied, self.profile, token)
        self.assertNotIn('Заявки мне', denied.replies[-1].text)

        self.cls.request.return_value = (200, dict(bookings=[], total=0, has_next=False, offer_title='<Empty &>'))
        empty = FakeMessage()
        await self.cls.listing(empty, self.profile, 'i:h:0:' + payload)
        self.assertIn('Заявки офера «&lt;Empty &amp;&gt;»', empty.replies[-1].text)
        self.assertIn('Заявок пока нет.', empty.replies[-1].text)

    async def test_confirmed_cancel_uses_booking_word_and_back_does_not_write(self):
        self.booking.update(role='owner', status='confirmed')
        callback = FakeCallback('sb:cancel:7')
        await self.module.booking_callback(callback, FakeState())
        self.assertIn('Отменить бронь?', callback.message.replies[-1].text)
        self.assertEqual(self.cls.request.await_count, 1)
        await self.module.booking_callback(FakeCallback('sb:back:7'), FakeState())
        self.assertEqual(self.cls.request.await_count, 2)
        self.assertTrue(all(call.kwargs.get('method', 'get') == 'get' for call in self.cls.request.call_args_list))

    async def test_owner_completion_prompt_back_and_saved_terminal_card(self):
        self.booking.update(role='owner', status='confirmed', requester=dict(self.booking['requester'], first_name='<Client>'))
        callback = FakeCallback('sb:complete:7|i:a:0:token')
        await self.module.booking_callback(callback, FakeState())
        self.assertIn('Завершить бронь для «&lt;Client&gt;»?', callback.message.replies[-1].text)
        labels = [b.text for row in callback.message.replies[-1].reply_markup.inline_keyboard for b in row]
        self.assertEqual(labels[:2], ['Да, услуга оказана', 'Назад'])
        self.cls.request.reset_mock()
        await self.module.booking_callback(FakeCallback('sb:back:7|i:a:0:token'), FakeState())
        self.cls.request.assert_awaited_once_with(self.profile, booking_id='7')
        self.assertEqual(self.booking['status'], 'confirmed')
        self.cls.request.reset_mock()
        self.cls.request.side_effect = [(200, dict(booking=self.booking)),
            (200, dict(booking=dict(self.booking, status='completed')))]
        with mock.patch.object(self.cls, 'notify', mock.AsyncMock(return_value=True)):
            await self.module.booking_callback(FakeCallback('sb:complete_yes:7|i:a:0:token'), FakeState())
        self.cls.request.assert_any_await(self.profile, 'put', booking_id='7', action='complete')
        self.assertEqual(self.booking['status'], 'confirmed')

    async def test_completed_card_has_no_mutation_controls(self):
        self.booking.update(role='owner', status='completed', proof={'id': 9, 'file_id': 'saved', 'file_type': 'document'})
        self.module.me.bot = types.SimpleNamespace(send_document=mock.AsyncMock())
        await self.cls.show(FakeMessage(), self.profile, self.booking)
        labels = [b.text for row in self.module.me.bot.send_document.call_args.kwargs['reply_markup'].inline_keyboard for b in row]
        self.assertIn('Связаться', labels)
        self.assertNotIn('Услуга оказана', labels)
        self.assertNotIn('Отменить бронь', labels)
        self.assertNotIn('Заменить скрин', labels)

    async def test_completion_notification_has_safe_client_actions_and_ack_suppression(self):
        event = dict(id=12, kind='complete', actor_id=1, payload={})
        self.booking.update(status='completed', requester=dict(self.booking['requester'], user_id=2, tg_data=[dict(tg_uid=55)]),
                            owner=dict(self.booking['owner'], user_id=1, tg_data=[dict(tg_uid=66)]), notifications=[event], friend_terms='discount')
        send = mock.AsyncMock(return_value=types.SimpleNamespace(message_id=202))
        self.module.me.bot = types.SimpleNamespace(send_message=send)
        for attitude, label in (('t', 'Вы доверяете исполнителю'), ('mt', 'Изменить отношение'),
                                (None, 'Доверяю исполнителю'), ('a', 'Доверяю исполнителю')):
            event['payload'] = {}
            send.reset_mock()
            with mock.patch.object(self.module.UniversalOffer, 'trust_state',
                                   mock.AsyncMock(return_value=(True, attitude))):
                self.assertTrue(await self.cls.notify(self.profile, self.booking))
            buttons = [b for row in send.call_args_list[0].kwargs['reply_markup'].inline_keyboard for b in row]
            callbacks = [b.callback_data for b in buttons]
            self.assertIn(label, [b.text for b in buttons])
            self.assertIn('sb:contact:7', callbacks)
            self.assertIn('sb:open:7', callbacks)
            self.assertIn('svc:share:' + self.booking['offer_sid'], callbacks)
        event['payload']['delivered'] = {'55': 202}
        send.reset_mock()
        with mock.patch.object(self.module.UniversalOffer, 'trust_state', mock.AsyncMock(return_value=(False, None))):
            self.assertTrue(await self.cls.notify(self.profile, self.booking))
        send.assert_not_awaited()

        event['payload'] = {}
        send.reset_mock()
        with mock.patch.object(self.module.UniversalOffer, 'trust_state', mock.AsyncMock(return_value=(False, None))):
            self.assertTrue(await self.cls.notify(self.profile, self.booking))
        buttons = [b for row in send.call_args_list[0].kwargs['reply_markup'].inline_keyboard for b in row]
        self.assertFalse(any(b.callback_data.startswith('svc:trust:') for b in buttons))
        self.assertIn('svc:share:' + self.booking['offer_sid'], [b.callback_data for b in buttons])
        event['payload'] = {}
        self.cls.request.return_value = (500, {})
        self.assertFalse(await self.cls.notify(self.profile, self.booking))
        self.assertEqual(self.booking['status'], 'completed')
        self.assertFalse(event['payload'].get('delivered'))
        send.side_effect = RuntimeError('offline')
        self.assertFalse(await self.cls.notify(self.profile, self.booking))
        self.assertEqual(self.booking['status'], 'completed')

    def _proof_delivery_booking(self):
        requester = dict(self.booking['requester'], user_id=2, tg_data=[dict(tg_uid=55), dict(tg_uid=56)])
        owner = dict(self.booking['owner'], user_id=1, tg_data=[dict(tg_uid=77), dict(tg_uid=78)])
        event = dict(id=9, kind='proof', actor_id=2,
                     payload={'delivered': {'77': 100}},
                     media=dict(file_id='saved', file_type='document'))
        self.booking.update(requester=requester, owner=owner, status='payment_proof_submitted',
                            proof=dict(id=9, file_id='saved', file_type='document'), notifications=[event])
        return event

    async def test_notify_sends_only_missing_accounts_and_saved_state(self):
        event = self._proof_delivery_booking()
        event['payload']['delivered'] = {'77': 100}
        send = mock.AsyncMock(return_value=types.SimpleNamespace(message_id=201))
        self.module.me.bot = types.SimpleNamespace(send_document=send)
        self.assertTrue(await self.cls.notify(self.profile, self.booking))
        self.assertEqual([call.kwargs['chat_id'] for call in send.call_args_list], [78])
        replacement = dict(id=10, kind='proof', actor_id=2, payload={},
                           media=dict(file_id='new', file_type='document'))
        self.booking['notifications'] = [event, replacement]
        self.booking['proof'] = dict(id=10, file_id='new', file_type='document')
        send.reset_mock()
        self.assertTrue(await self.cls.notify(self.profile, self.booking))
        self.assertEqual([call.kwargs['document'] for call in send.call_args_list], ['new', 'new'])

    async def test_notify_missing_recipient_or_transport_failure_is_false(self):
        self._proof_delivery_booking()
        self.booking['owner']['tg_data'] = []
        self.module.me.bot = types.SimpleNamespace(send_document=mock.AsyncMock())
        self.assertFalse(await self.cls.notify(self.profile, self.booking))
        self.booking['owner']['tg_data'] = [dict(tg_uid=77)]
        self.booking['notifications'][0]['payload']['delivered'] = {}
        self.module.me.bot.send_document.side_effect = RuntimeError('offline')
        self.assertFalse(await self.cls.notify(self.profile, self.booking))

    async def test_delivery_ack_failure_keeps_saved_proof_and_reports_failure(self):
        self._proof_delivery_booking()
        self.cls.request.side_effect = [(500, {}), (500, {})]
        self.module.me.bot = types.SimpleNamespace(
            send_document=mock.AsyncMock(return_value=types.SimpleNamespace(message_id=201)))
        self.assertFalse(await self.cls.notify(self.profile, self.booking))
        self.assertEqual(self.booking['status'], 'payment_proof_submitted')
        self.assertEqual(self.booking['proof']['file_id'], 'saved')

    async def test_notify_ignores_historical_or_status_mismatched_events(self):
        old = dict(id=9, kind='proof', actor_id=2, payload={},
                   media=dict(file_id='old', file_type='document'))
        current = dict(id=10, kind='proof', actor_id=2, payload={},
                       media=dict(file_id='new', file_type='document'))
        self.booking.update(status='payment_proof_submitted', proof=dict(id=10, file_id='new', file_type='document'),
                            requester=dict(uuid=str(uuid4()), user_id=2, tg_data=[dict(tg_uid=55)]),
                            owner=dict(uuid=str(uuid4()), user_id=1, tg_data=[dict(tg_uid=77)]), notifications=[old, current])
        send = mock.AsyncMock(return_value=types.SimpleNamespace(message_id=300))
        self.module.me.bot = types.SimpleNamespace(send_document=send)
        self.assertEqual(self.cls.current_events(self.booking), [current])
        result = await self.cls.notify(self.profile, self.booking)
        self.assertTrue(result, (send.await_count, self.cls.request.call_args_list, self.booking))
        self.assertEqual([call.kwargs['document'] for call in send.call_args_list], ['new'])
        self.booking['status'] = 'confirmed'
        self.assertFalse(await self.cls.notify(self.profile, self.booking))

    async def test_old_retry_callback_only_refreshes_current_card(self):
        for role in ('requester', 'owner'):
            self._proof_delivery_booking()
            self.booking['role'] = role
            if role == 'owner':
                self.booking['status'] = 'confirmed'
                self.booking['notifications'] = [dict(id=12, kind='confirm', actor_id=1, payload={})]
                self.booking['proof'] = None
            send = mock.AsyncMock()
            self.module.me.bot = types.SimpleNamespace(send_document=send, send_message=mock.AsyncMock())
            self.cls.request.return_value = (200, dict(booking=self.booking))
            await self.module.booking_callback(FakeCallback('sb:retry:7'), FakeState())
            self.assertTrue(all(call.kwargs.get('method', 'get') == 'get'
                                for call in self.cls.request.call_args_list))
            self.assertFalse(any(call.kwargs.get('action') == 'delivered'
                                 for call in self.cls.request.call_args_list))
            self.cls.request.reset_mock()

    def test_caption_preserves_fitting_text_and_shortens_only_display_labels(self):
        self.booking['title'] = '<&💳' * 90
        caption = self.cls.card_caption(self.booking)
        self.assertIn(html.escape(self.booking['title']), caption)
        self.booking['owner']['first_name'] = '💳&' * 1000
        self.booking['requester']['first_name'] = '<💳' * 1000
        caption = self.cls.card_caption(self.booking)
        visible = html.unescape(re.sub(r'<[^>]*>', '', caption))
        self.assertLessEqual(len(visible.encode('utf-16-le')) // 2, 1024)
        self.assertEqual(caption.count('</a>'), 3)
        self.assertIn('120.50 ₽', visible)
