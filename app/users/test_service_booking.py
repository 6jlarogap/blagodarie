from decimal import Decimal
from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from rest_framework.test import APIClient
from contact.models import CurrentState, Key, KeyType
from .models import (Profile, RentalOffer, ServiceBooking as Booking, ServiceBookingCounter,
                     ServiceOfferReferrer)


@override_settings(TELEGRAM_BOT_TOKEN='service-test')
class ServiceBookingTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.owner = User.objects.create_user(username='master')
        self.client_user = User.objects.create_user(username='client')
        self.other = User.objects.create_user(username='other')
        for user in (self.owner, self.client_user, self.other):
            Profile.objects.create(user=user)
        key_type, _ = KeyType.objects.get_or_create(pk=KeyType.BANKING_DETAILS_ID, defaults={'title': 'Bank'})
        Key.objects.create(owner=self.owner, type=key_type, value='private bank')
        self.offer = RentalOffer.objects.create(owner=self.owner, kind='service', status='active',
                                               title='Service', advance_amount='120.50', price_text='Public price')

    def call(self, method='post', user=None, **data):
        data.update(tg_token='service-test', user_uuid=str((user or self.client_user).profile.uuid))
        return getattr(self.client, method)('/api/service/booking/', data, format='json')

    def create(self, **data):
        result = self.call(offer_sid=self.offer.offer_sid, **data)
        self.assertEqual(result.status_code, 200, result.data)
        booking = result.data['booking']
        if booking['status'] == 'awaiting_approval':
            result = self.call('put', user=self.owner, booking_id=booking['id'], action='approve')
            self.assertEqual(result.status_code, 200, result.data)
            booking = result.data['booking']
        return booking

    def mistrust(self, user_from, user_to, reverse=False):
        return CurrentState.objects.update_or_create(
            user_from=user_to if reverse else user_from,
            user_to=user_from if reverse else user_to,
            defaults={'attitude': CurrentState.MISTRUST})[0]

    def test_direct_mistrust_blocks_enrollment_recipient_and_new_booking(self):
        referrer = User.objects.create_user(username='referrer01')
        Profile.objects.create(user=referrer)
        Key.objects.create(owner=referrer, type_id=KeyType.BANKING_DETAILS_ID, value='referrer bank')
        ServiceOfferReferrer.objects.create(offer=self.offer, referrer=referrer)
        for user_from, user_to, action in (
                (self.owner, referrer, 'enroll'),
                (self.client_user, referrer, 'recipient'),
                (self.owner, referrer, 'recipient'),
                (self.client_user, self.owner, 'recipient'),
                (self.client_user, referrer, 'booking'),
                (self.owner, referrer, 'booking'),
                (self.client_user, self.owner, 'booking')):
            for reverse in (False, True):
                with self.subTest(action=action, reverse=reverse):
                    state = self.mistrust(user_from, user_to, reverse)
                    if action == 'enroll':
                        result = self.call(user=referrer, action='enroll', offer_sid=self.offer.offer_sid)
                    elif action == 'recipient':
                        result = self.call('get', user=self.client_user, action='recipient',
                                           offer_sid=self.offer.offer_sid, recipient_sid=referrer.username)
                    else:
                        result = self.call(user=self.client_user, offer_sid=self.offer.offer_sid,
                                           recipient_sid=referrer.username if user_to == referrer else None)
                    self.assertEqual(result.status_code, 400, (action, reverse, result.data))
                    if action == 'enroll':
                        self.assertIn('Подключение недоступно', result.data['message'])
                    elif action == 'booking' and user_from == self.owner and user_to == referrer:
                        self.assertEqual(result.data['message'], 'Реферальная ссылка недоступна для нового бронирования.')
                    elif action == 'booking':
                        self.assertIn('недоверие', result.data['message'])
                    self.assertFalse(Booking.objects.exists())
                    if action == 'booking' and user_to == referrer:
                        direct = self.call(offer_sid=self.offer.offer_sid)
                        self.assertEqual(direct.status_code, 200, direct.data)
                        Booking.objects.filter(pk=direct.data['booking']['id']).delete()
                    state.delete()
                    Booking.objects.filter(offer=self.offer, requester=self.client_user,
                                            status__in=('awaiting_approval', 'awaiting_payment')).delete()
        state = self.mistrust(self.owner, referrer)
        direct = self.call(user=self.client_user, offer_sid=self.offer.offer_sid)
        self.assertEqual(direct.status_code, 200, direct.data)
        Booking.objects.filter(pk=direct.data['booking']['id']).delete()
        state.delete()
        self.mistrust(self.other, referrer)
        self.mistrust(self.client_user, self.other)
        lookup = self.call('get', action='recipient', offer_sid=self.offer.offer_sid,
                           recipient_sid=referrer.username)
        self.assertEqual(lookup.status_code, 200, lookup.data)
        allowed = self.call(user=self.client_user, offer_sid=self.offer.offer_sid)
        self.assertEqual(allowed.status_code, 200, allowed.data)

    def test_pending_approval_rechecks_frozen_recipient_mistrust_without_writes(self):
        recipient = User.objects.create_user(username='payee00001')
        Profile.objects.create(user=recipient)
        Key.objects.create(owner=recipient, type_id=KeyType.BANKING_DETAILS_ID, value='recipient bank')
        ServiceOfferReferrer.objects.create(offer=self.offer, referrer=recipient)
        booking = self.call(user=self.client_user, offer_sid=self.offer.offer_sid,
                            recipient_sid=recipient.username).data['booking']
        recovered = self.call(user=self.client_user, offer_sid=self.offer.offer_sid,
                              recipient_sid='stale@@@')
        self.assertEqual(recovered.status_code, 200, recovered.data)
        self.assertEqual(recovered.data['booking']['id'], booking['id'])
        state = self.mistrust(self.owner, recipient)
        before_events = Booking.objects.get(pk=booking['id']).events.count()
        denied = self.call('put', user=self.owner, booking_id=booking['id'], action='approve')
        self.assertEqual(denied.status_code, 400)
        saved = Booking.objects.get(pk=booking['id'])
        self.assertEqual(saved.status, 'awaiting_approval')
        self.assertEqual(saved.events.count(), before_events)
        state.delete()
        approved = self.call('put', user=self.owner, booking_id=booking['id'], action='approve')
        self.assertEqual(approved.status_code, 200, approved.data)
        self.assertEqual(Booking.objects.get(pk=booking['id']).events.filter(kind='approve').count(), 1)
        state = self.mistrust(self.client_user, self.owner)
        idempotent = self.call('put', user=self.owner, booking_id=booking['id'], action='approve')
        self.assertEqual(idempotent.status_code, 200, idempotent.data)
        state.delete()
        state = self.mistrust(self.owner, recipient)
        proof = self.call('put', user=self.client_user, booking_id=booking['id'], action='proof',
                          media=dict(chat_id=123, message_id=901, file_id='proof', file_type='photo'))
        self.assertEqual(proof.status_code, 200, proof.data)
        confirmed = self.call('put', user=recipient, booking_id=booking['id'], action='confirm',
                              proof_id=proof.data['booking']['proof']['id'])
        self.assertEqual(confirmed.status_code, 200, confirmed.data)
        self.assertEqual(self.call('put', user=self.client_user, booking_id=booking['id'], action='cancel').status_code, 200)
        state.delete()
        Booking.objects.filter(pk=booking['id']).delete()

        for user_from, user_to in ((self.client_user, self.owner),
                                   (self.owner, recipient), (self.client_user, recipient)):
            for reverse in (False, True):
                with self.subTest(approval_pair=(user_from.username, user_to.username), reverse=reverse):
                    fresh = self.call(user=self.client_user, offer_sid=self.offer.offer_sid,
                                      recipient_sid=recipient.username).data['booking']
                    state = self.mistrust(user_from, user_to, reverse)
                    before = Booking.objects.get(pk=fresh['id']).events.count()
                    denied = self.call('put', user=self.owner, booking_id=fresh['id'], action='approve')
                    self.assertEqual(denied.status_code, 400)
                    if user_from == self.owner or user_to == self.owner:
                        self.assertIn('Одобрение недоступно', denied.data['message'])
                    else:
                        self.assertEqual(denied.data['message'], 'Реферальная ссылка недоступна для нового бронирования.')
                    self.assertEqual(Booking.objects.get(pk=fresh['id']).status, 'awaiting_approval')
                    self.assertEqual(Booking.objects.get(pk=fresh['id']).events.count(), before)
                    state.delete()
                    approved = self.call('put', user=self.owner, booking_id=fresh['id'], action='approve')
                    self.assertEqual(approved.status_code, 200, approved.data)
                    Booking.objects.filter(pk=fresh['id']).delete()

    def test_booking_mistrust_direction_copy_and_retry(self):
        self.owner.first_name = '<&> Owner'
        self.owner.save(update_fields=('first_name',))
        cases = (
            (False, 'Вы установили недоверие <&> Owner. Отмените его и повторите бронирование.'),
            (True, 'Бронирование недоступно: <&> Owner установил(а) вам недоверие. Попросите отменить его и повторите бронирование.'),
        )
        for reverse, expected in cases:
            state = self.mistrust(self.client_user, self.owner, reverse)
            denied = self.call(user=self.client_user, offer_sid=self.offer.offer_sid)
            self.assertEqual(denied.data['message'], expected)
            state.delete()
        first = self.mistrust(self.client_user, self.owner)
        second = self.mistrust(self.owner, self.client_user)
        mutual = self.call(user=self.client_user, offer_sid=self.offer.offer_sid)
        self.assertEqual(mutual.data['message'],
                         'Бронирование недоступно: Вы установили недоверие <&> Owner. Также <&> Owner '
                         'установил(а) вам недоверие. Отмените своё недоверие, попросите <&> Owner отменить '
                         'его недоверие и повторите бронирование.')
        first.delete(); second.delete()
        self.assertEqual(self.call(user=self.client_user, offer_sid=self.offer.offer_sid).status_code, 200)

    def test_service_identity_rejects_legacy_keys_and_invalid_sids(self):
        for key in ('offer_uuid', 'service_uuid', 'uuid', 'offer_id', 'rental_offer_id'):
            for method in ('get', 'post'):
                for values in ({key: str(self.offer.uuid)},
                               {key: str(self.offer.uuid), 'offer_sid': self.offer.offer_sid}):
                    with self.subTest(key=key, method=method, values=values):
                        self.assertEqual(self.call(method, **values).status_code, 400)
        for sid in ('', 'too-short', str(self.offer.uuid), 'A' * 22, 1234567890, None):
            self.assertEqual(self.call(offer_sid=sid).status_code, 400)
        booking = self.call(offer_sid=self.offer.offer_sid).data['booking']
        self.assertEqual(booking['offer_sid'], self.offer.offer_sid)
        self.assertNotIn('offer_uuid', booking)

    def test_new_booking_waits_for_owner_and_approval_is_idempotent(self):
        result = self.call(offer_sid=self.offer.offer_sid)
        self.assertEqual(result.data['booking']['status'], 'awaiting_approval')
        booking_id = result.data['booking']['id']
        self.assertEqual(self.call('get', user=self.owner, direction='incoming').data['total'], 1)
        self.assertEqual(self.call('put', user=self.other, booking_id=booking_id, action='approve').status_code, 403)
        self.assertEqual(self.call('put', booking_id=booking_id, action='proof', media=dict(
            chat_id=123, message_id=1, file_id='saved', file_type='photo')).status_code, 400)
        event_id = Booking.objects.get(pk=booking_id).events.get(kind='created').pk
        from unittest.mock import patch
        with patch.object(Profile, 'tg_data', return_value=[dict(tg_uid=555)]):
            self.assertEqual(self.call('put', booking_id=booking_id, action='delivered', event_id=event_id,
                                       chat_id=555, message_id=1).status_code, 403)
            self.assertEqual(self.call('put', user=self.owner, booking_id=booking_id, action='delivered',
                                       event_id=event_id, chat_id=555, message_id=1).status_code, 200)
        self.assertEqual(self.call('put', user=self.owner, booking_id=booking_id, action='approve').status_code, 200)
        self.assertEqual(self.call('put', user=self.owner, booking_id=booking_id, action='approve').status_code, 200)
        self.assertEqual(Booking.objects.get(pk=booking_id).events.filter(kind='approve').count(), 1)

    def test_referrer_enrollment_is_per_offer_and_routes_snapshot(self):
        referrer = User.objects.create_user(username='ReFeRrEr01')
        Profile.objects.create(user=referrer)
        forwarded = User.objects.create_user(username='Forward001')
        Profile.objects.create(user=forwarded)
        no_bank = User.objects.create_user(username='nobank001')
        Profile.objects.create(user=no_bank)
        Key.objects.create(owner=referrer, type_id=KeyType.BANKING_DETAILS_ID, value='referrer bank')
        Key.objects.create(owner=forwarded, type_id=KeyType.BANKING_DETAILS_ID, value='forwarded bank')
        second = RentalOffer.objects.create(owner=self.owner, kind='service', status='active',
                                            title='Second', advance_amount='10', price_text='Public')
        third = RentalOffer.objects.create(owner=self.owner, kind='service', status='active',
                                           title='Third', advance_amount='10', price_text='Public')
        enrolled = self.call(user=referrer, action='enroll', offer_sid=self.offer.offer_sid)
        self.assertEqual(enrolled.status_code, 200)
        self.assertEqual(enrolled.data['referrer_sid'], 'ReFeRrEr01')
        self.assertEqual(self.call(user=forwarded, offer_sid=self.offer.offer_sid).status_code, 200)
        forwarded_enrolled = self.call(user=forwarded, action='enroll', offer_sid=self.offer.offer_sid)
        self.assertEqual(forwarded_enrolled.status_code, 200)
        self.assertEqual(forwarded_enrolled.data['referrer_sid'], 'Forward001')
        self.assertEqual(forwarded_enrolled.data['offer_sid'], self.offer.offer_sid)
        self.assertEqual(ServiceOfferReferrer.objects.filter(offer=self.offer).count(), 2)
        self.assertEqual(ServiceOfferReferrer.objects.filter(offer=self.offer, referrer=forwarded).count(), 1)
        self.assertEqual(self.call(user=referrer, action='enroll', offer_sid=self.offer.offer_sid).status_code, 200)
        self.assertEqual(ServiceOfferReferrer.objects.filter(offer=self.offer).count(), 2)
        self.assertEqual(self.call(user=referrer, action='enroll', offer_sid=second.offer_sid).status_code, 200)
        self.assertEqual(self.call(user=no_bank, action='enroll', offer_sid=self.offer.offer_sid).status_code, 400)
        self.assertEqual(self.call(user=referrer, action='enroll', offer_sid='bad-sid').status_code, 400)
        self.assertEqual(self.call(user=self.owner, action='enroll', offer_sid=self.offer.offer_sid).status_code, 400)
        inactive = RentalOffer.objects.create(owner=self.owner, kind='service', status='paused', title='Paused')
        self.assertEqual(self.call(user=forwarded, action='enroll', offer_sid=inactive.offer_sid).status_code, 400)
        from unittest.mock import patch
        with patch('users.service_booking.ServiceBookingAPI.rental_mistrust_owner_ids', return_value={self.owner.pk}):
            self.assertEqual(self.call(user=forwarded, action='enroll', offer_sid=self.offer.offer_sid).status_code, 400)
        lookup = self.call('get', user=self.client_user, action='recipient', offer_sid=self.offer.offer_sid,
                           recipient_sid='ReFeRrEr01')
        self.assertEqual(lookup.status_code, 200)
        booking = self.call(user=self.client_user, offer_sid=self.offer.offer_sid, recipient_sid='ReFeRrEr01').data['booking']
        self.assertEqual(str(booking['recipient']['uuid']), str(referrer.profile.uuid))
        self.assertEqual(booking['recipient_payment_info_snapshot'], 'referrer bank')
        self.assertEqual(self.call(user=self.other, offer_sid=self.offer.offer_sid, recipient_sid='unknown01').status_code, 400)
        self.assertEqual(self.call(user=self.other, offer_sid=third.offer_sid, recipient_sid='ReFeRrEr01').status_code, 400)

        forwarded_booking = self.call(user=self.other, offer_sid=self.offer.offer_sid, recipient_sid='Forward001').data['booking']
        self.assertEqual(str(forwarded_booking['recipient']['uuid']), str(forwarded.profile.uuid))
        self.assertEqual(forwarded_booking['recipient_payment_info_snapshot'], 'forwarded bank')

    def test_unapproved_cancelled_booking_rejects_proof_and_decline_is_terminal(self):
        booking = self.call(offer_sid=self.offer.offer_sid).data['booking']
        bid = booking['id']
        self.assertEqual(self.call('put', booking_id=bid, action='cancel').status_code, 200)
        self.assertEqual(self.call('put', user=self.owner, booking_id=bid, action='approve').status_code, 400)
        self.assertEqual(self.call('put', booking_id=bid, action='proof', media=dict(
            chat_id=123, message_id=1, file_id='saved', file_type='photo')).status_code, 400)
        declined = self.call(offer_sid=self.offer.offer_sid, user=self.other).data['booking']
        self.assertEqual(self.call('put', user=self.other, booking_id=declined['id'], action='approve').status_code, 403)
        self.assertEqual(self.call('put', user=self.owner, booking_id=declined['id'], action='decline').status_code, 200)
        self.assertEqual(self.call('put', user=self.owner, booking_id=declined['id'], action='decline').status_code, 200)
        self.assertEqual(self.call('put', user=self.owner, booking_id=declined['id'], action='approve').status_code, 400)
        self.assertEqual(self.call('put', user=self.other, booking_id=declined['id'], action='proof', media=dict(
            chat_id=123, message_id=2, file_id='saved', file_type='photo')).status_code, 400)

    def test_create_reopen_snapshot_and_isolation(self):
        first = self.create()
        self.assertEqual(first['amount_suggested'], '120.50')
        self.assertEqual(first['recipient_payment_info_snapshot'], 'private bank')
        self.assertEqual(self.create()['id'], first['id'])
        self.assertNotEqual(self.create(user=self.other)['id'], first['id'])
        self.offer.advance_amount = Decimal('450')
        self.offer.status = 'paused'
        self.offer.save()
        Key.objects.filter(owner=self.owner, type_id=KeyType.BANKING_DETAILS_ID).update(value='changed bank')
        self.assertEqual(self.create()['recipient_payment_info_snapshot'], 'private bank')
        self.assertEqual(self.create()['amount_suggested'], '120.50')
        self.assertEqual(self.call('get', user=self.owner, booking_id=first['id']).status_code, 200)
        self.assertEqual(self.call('get', user=self.other, booking_id=first['id']).status_code, 403)
        self.assertEqual(self.call(user=self.owner, offer_sid=self.offer.offer_sid).status_code, 403)
        auth = dict(tg_token='service-test', user_uuid=str(self.owner.profile.uuid), reservation_id=first['id'], action='cancel')
        self.assertEqual(self.client.put('/api/rental/reservation/', auth, format='json').status_code, 400)
        self.assertEqual(self.client.post('/api/rental/reservation/payment_proof/', auth, format='json').status_code, 400)
        self.assertFalse(self.client.get('/api/rental/reservation/', auth).data['reservations'])
        self.assertEqual(Booking.objects.get(pk=first['id']).status, 'awaiting_payment')

    def test_inactive_and_draft_refuse_new_booking(self):
        for status in ('draft', 'paused', 'archived'):
            self.offer.status = status
            self.offer.save()
            self.assertEqual(self.call(offer_sid=self.offer.offer_sid).status_code, 400)


    def test_proof_identity_replacement_and_permissions(self):
        booking = self.create()
        data = dict(action='proof', booking_id=booking['id'], media=dict(
            chat_id=123, message_id=1, file_id='photo-one', file_type='photo'))
        first = self.call('put', **data)
        self.assertEqual(first.status_code, 200, first.data)
        proof = first.data['booking']['proof']
        self.assertEqual(proof['file_id'], 'photo-one')
        self.assertEqual(self.call('put', **data).data['booking']['proof']['id'], proof['id'])
        self.assertEqual(self.call('put', user=self.owner, **data).status_code, 403)
        self.assertEqual(self.call('put', user=self.other, **data).status_code, 403)
        data['media'].update(message_id=2, file_type='document', file_id='doc-two')
        second = self.call('put', **data)
        self.assertEqual(second.status_code, 200, second.data)
        self.assertNotEqual(second.data['booking']['proof']['id'], proof['id'])
        self.assertEqual(Booking.objects.get(pk=booking['id']).events.filter(kind='proof').count(), 2)
        data['media']['file_type'] = 'video'
        self.assertEqual(self.call('put', **data).status_code, 400)


    def test_confirm_is_atomic_idempotent_and_revision_bound(self):
        booking = self.create()
        data = dict(action='proof', booking_id=booking['id'], media=dict(
            chat_id=123, message_id=1, file_id='photo-one', file_type='photo'))
        first = self.call('put', **data).data['booking']['proof']['id']
        data['media']['message_id'] = 2
        second = self.call('put', **data).data['booking']['proof']['id']
        confirm = dict(action='confirm', booking_id=booking['id'], proof_id=first)
        self.assertEqual(self.call('put', user=self.owner, **confirm).status_code, 409)
        confirm['proof_id'] = second
        self.assertEqual(self.call('put', **confirm).status_code, 403)
        self.assertEqual(self.call('put', user=self.other, **confirm).status_code, 403)
        from unittest.mock import patch
        with patch('users.service_booking.Event.objects.create', side_effect=RuntimeError('rollback')):
            with self.assertRaises(RuntimeError):
                self.call('put', user=self.owner, **confirm)
        self.assertEqual(Booking.objects.get(pk=booking['id']).status, 'payment_proof_submitted')
        self.assertFalse(ServiceBookingCounter.objects.exists())
        for _ in range(2):
            result = self.call('put', user=self.owner, **confirm)
            self.assertEqual(result.status_code, 200, result.data)
        self.assertEqual(ServiceBookingCounter.objects.get(owner=self.owner).confirmed_count, 1)
        self.assertEqual(self.call('put', **data).status_code, 400)


    def test_cancel_retains_history_late_proof_and_releases_slot(self):
        for actor in (self.client_user, self.owner):
            booking = self.create()
            bid = booking['id']
            proof_data = dict(action='proof', booking_id=bid, media=dict(
                chat_id=123, message_id=bid, file_id='saved', file_type='photo'))
            proof = self.call('put', **proof_data).data['booking']['proof']['id']
            self.assertEqual(self.call('put', user=self.owner, booking_id=bid, action='confirm', proof_id=proof).status_code, 200)
            self.assertEqual(self.call('put', user=self.other, booking_id=bid, action='cancel').status_code, 403)
            for _ in range(2):
                cancelled = self.call('put', user=actor, booking_id=bid, action='cancel')
                self.assertEqual(cancelled.status_code, 200, cancelled.data)
            self.assertEqual(self.call('put', user=self.owner, booking_id=bid, action='confirm', proof_id=proof).status_code, 400)
            proof_data['media']['message_id'] += 100
            late = self.call('put', **proof_data)
            self.assertEqual(late.status_code, 200, late.data)
            self.assertEqual(late.data['booking']['status'], 'cancelled')
            saved = Booking.objects.get(pk=bid)
            self.assertEqual(saved.events.filter(kind='proof').count(), 2)
            self.assertTrue(saved.events.get(event_key='cancel').payload['previous_status'] == 'confirmed')
        self.assertEqual(ServiceBookingCounter.objects.get(owner=self.owner).confirmed_count, 2)
        self.assertNotEqual(self.create()['id'], bid)

    def test_cancel_before_proof_and_completed_refuses(self):
        bid = self.create()['id']
        self.assertEqual(self.call('put', action='cancel', booking_id=bid).status_code, 200)
        self.assertFalse(ServiceBookingCounter.objects.exists())
        bid = self.create()['id']
        Booking.objects.filter(pk=bid).update(status='completed')
        self.assertEqual(self.call('put', action='cancel', booking_id=bid).status_code, 400)

    def test_unsubmitted_draft_only_visible_to_requester(self):
        bid = self.create()['id']
        self.owner.first_name = 'Executor'
        self.owner.save()
        outgoing = self.call('get').data
        self.assertEqual(outgoing['total'], 1)
        self.assertEqual(outgoing['bookings'][0]['participant']['first_name'], 'Executor')
        self.assertEqual(self.call('get', user=self.owner, direction='incoming').data['total'], 0)
        self.assertEqual(self.call('get', user=self.owner, direction='incoming', offer_sid=self.offer.offer_sid).data['total'], 0)
        self.call('put', booking_id=bid, action='proof', media=dict(file_id='saved', file_type='photo', chat_id=123, message_id=1))
        self.assertEqual(self.call('get', user=self.owner, direction='incoming').data['total'], 1)
        self.assertEqual(self.call('get').data['total'], 1)

    def test_paginated_lists_visibility_order_counts_and_history(self):
        for i in range(53):
            offer = RentalOffer.objects.create(owner=self.owner, kind='service', status='active',
                                               title='Service %s' % i, advance_amount='10', price_text='secret')
            Booking.objects.create(offer=offer, requester=self.client_user, amount_suggested='10',
                recipient_payment_info_snapshot='secret', status='payment_proof_submitted' if i % 3 == 0 else 'confirmed')
        seen = []
        for page in range(11):
            result = self.call('get', user=self.owner, direction='incoming', page=page)
            self.assertEqual(result.status_code, 200, result.data)
            self.assertEqual(result.data['total'], 53)
            self.assertEqual(result.data['has_next'], page < 10)
            self.assertNotIn('secret', str(result.data))
            seen.extend(b['id'] for b in result.data['bookings'])
        self.assertEqual(len(set(seen)), 53)
        self.assertEqual(sum(self.call('get', user=self.owner, direction='incoming').data['pending_counts'].values()), 18)
        self.assertEqual(self.call('get').data['total'], 53)
        self.assertEqual(self.call('get', user=self.other).data['total'], 0)
        self.assertEqual(self.call('get', offer_sid=self.offer.offer_sid).status_code, 200)
        self.assertEqual(self.call('get', user=self.owner, direction='incoming', offer_sid=self.offer.offer_sid).data['total'], 0)
        Booking.objects.filter(pk=seen[0]).update(status='cancelled')
        history = self.call('get', history='history').data
        self.assertEqual([b['id'] for b in history['bookings']], seen[:1])
        self.assertEqual(self.call('get', page=-1).status_code, 400)
        self.assertEqual(self.call('get', direction='invalid').status_code, 400)


    def test_hidden_offer_and_delivery_ack_boundaries(self):
        from unittest.mock import patch
        with patch('users.service_booking.ServiceBookingAPI.rental_mistrust_owner_ids', return_value={self.owner.pk}):
            self.assertEqual(self.call(offer_sid=self.offer.offer_sid).status_code, 400)
        bid = self.create()['id']
        result = self.call('put', booking_id=bid, action='proof', media=dict(
            file_id='saved', file_type='photo', chat_id=123, message_id=1))
        proof = result.data['booking']['proof']['id']
        data = dict(booking_id=bid, action='delivered', event_id=proof, chat_id=555, message_id=20)
        self.assertEqual(self.call('put', **data).status_code, 403)
        self.assertEqual(self.call('put', user=self.other, **data).status_code, 403)
        with patch.object(Profile, 'tg_data', return_value=[dict(tg_uid=555)]):
            self.assertEqual(self.call('put', user=self.owner, **data).status_code, 200)
            self.assertEqual(self.call('put', user=self.owner, **data).status_code, 200)
        self.assertEqual(Booking.objects.get(pk=bid).events.get(pk=proof).payload['delivered'], {'555': 20})
        public = self.client.get('/api/rental/offer/', dict(uuid=str(self.offer.uuid), kind='service'))
        self.assertNotIn('private bank', str(public.data))

    def test_offer_filter_isolated_across_pages_and_global_lists(self):
        offers = [self.offer]
        for title in ('Second service', 'Empty service'):
            offers.append(RentalOffer.objects.create(owner=self.owner, kind='service', status='active',
                title=title, advance_amount='10', price_text='Public price'))
        requesters = [self.client_user]
        for index in range(6):
            user = User.objects.create_user(username='page-client-%s' % index)
            Profile.objects.create(user=user)
            requesters.append(user)
        active_ids, history_ids = {}, {}
        for offer in offers[:2]:
            active_ids[offer.pk] = []
            history_ids[offer.pk] = []
            for index in range(6):
                active_ids[offer.pk].append(Booking.objects.create(
                    offer=offer, requester=requesters[index], amount_suggested='10',
                    recipient_payment_info_snapshot='private bank', status='confirmed').pk)
                history_ids[offer.pk].append(Booking.objects.create(
                    offer=offer, requester=self.client_user, amount_suggested='10',
                    recipient_payment_info_snapshot='private bank', status='cancelled').pk)
            Booking.objects.create(offer=offer, requester=requesters[6], amount_suggested='10',
                recipient_payment_info_snapshot='private bank', status='awaiting_payment')

        for offer, expected in ((offers[0], active_ids[offers[0].pk]), (offers[1], active_ids[offers[1].pk])):
            for page, page_ids in enumerate((expected[:5], expected[5:])):
                result = self.call('get', user=self.owner, direction='incoming',
                                   offer_sid=offer.offer_sid, page=page)
                self.assertEqual(result.status_code, 200, result.data)
                self.assertEqual(result.data['total'], 6)
                self.assertEqual(result.data['offer_title'], offer.title)
                self.assertEqual(result.data['has_next'], page == 0)
                self.assertEqual({item['id'] for item in result.data['bookings']}, set(page_ids))
            for page, page_ids in enumerate((history_ids[offer.pk][:5], history_ids[offer.pk][5:])):
                history = self.call('get', user=self.owner, direction='incoming', history='history',
                                    offer_sid=offer.offer_sid, page=page)
                self.assertEqual(history.data['total'], 6)
                self.assertEqual(history.data['offer_title'], offer.title)
                self.assertEqual(history.data['has_next'], page == 0)
                self.assertEqual({item['id'] for item in history.data['bookings']}, set(page_ids))

        empty = self.call('get', user=self.owner, direction='incoming', offer_sid=offers[2].offer_sid)
        self.assertEqual(empty.status_code, 200)
        self.assertEqual(empty.data['total'], 0)
        self.assertEqual(empty.data['offer_title'], offers[2].title)
        foreign = RentalOffer.objects.create(owner=self.other, kind='service', status='active',
            title='Foreign', advance_amount='10', price_text='Public price')
        self.assertEqual(self.call('get', user=self.owner, direction='incoming',
                                   offer_sid=foreign.offer_sid).status_code, 403)
        self.assertEqual(self.call('get', user=self.owner, direction='incoming',
                               offer_sid='not-a-sid').status_code, 400)
        self.assertEqual(self.call('get', user=self.owner, direction='incoming',
                               offer_sid='').status_code, 400)

        for history, expected in ((False, active_ids[offers[0].pk] + active_ids[offers[1].pk]),
                                  (True, history_ids[offers[0].pk] + history_ids[offers[1].pk])):
            seen = []
            for page in range(3):
                values = dict(user=self.owner, direction='incoming', page=page)
                if history:
                    values['history'] = 'history'
                result = self.call('get', **values)
                self.assertEqual(result.data['total'], 12)
                self.assertIsNone(result.data['offer_title'])
                self.assertEqual(result.data['has_next'], page < 2)
                seen.extend(item['id'] for item in result.data['bookings'])
            self.assertEqual(set(seen), set(expected))

    def test_outgoing_offer_scope_keeps_draft_and_orders_history_newest(self):
        draft = self.create()['id']
        Booking.objects.filter(pk=draft).update(status='awaiting_payment')
        active = self.call('get', offer_sid=self.offer.offer_sid).data
        self.assertEqual(active['total'], 1)
        self.assertEqual(active['bookings'][0]['id'], draft)
        ids = []
        for status in ('cancelled', 'completed') * 4:
            ids.append(Booking.objects.create(offer=self.offer, requester=self.client_user,
                amount_suggested='10', recipient_payment_info_snapshot='private bank', status=status).pk)
        history = self.call('get', history='history', offer_sid=self.offer.offer_sid).data
        self.assertEqual(history['total'], 8)
        self.assertEqual([item['id'] for item in history['bookings']], list(reversed(ids))[:5])
        self.assertEqual(self.call('get', user=self.other, offer_sid=self.offer.offer_sid).data['total'], 0)
        self.assertEqual(self.call('get', offer_sid='not-a-sid').status_code, 400)

    def test_recommender_attribution_is_validated_and_written_once(self):
        referrer = User.objects.create_user(username='referrer01')
        Profile.objects.create(user=referrer)
        booking = self.create(recommender_sid='referrer01')
        event = Booking.objects.get(pk=booking['id']).events.get(kind='created')
        self.assertEqual(event.payload['recommender']['sid'], 'referrer01')
        self.assertEqual(event.payload['recommender']['uuid'], str(referrer.profile.uuid))
        self.assertEqual(self.create(recommender_sid='otherref01')['id'], booking['id'])
        self.assertEqual(Booking.objects.get(pk=booking['id']).events.get(kind='created').payload['recommender']['sid'], 'referrer01')
        for invalid in ('REFERRER01', 'short', 123):
            self.assertEqual(self.call(recommender_sid=invalid).status_code, 400)

        for user, sid in ((self.owner, 'owner00001'), (self.client_user, 'client0001')):
            user.username = sid
            user.save(update_fields=('username',))
        User.objects.create_user(username='orphan0001')
        for sid in ('owner00001', 'client0001', 'unknown001', 'orphan0001'):
            Booking.objects.filter(pk=booking['id']).update(status='cancelled')
            booking = self.create(recommender_sid=sid)
            payload = Booking.objects.get(pk=booking['id']).events.get(kind='created').payload
            self.assertTrue(payload['approval_required'])
            self.assertIn('advance_terms', payload)

    def test_frozen_recipient_three_person_permissions_and_terms(self):
        payee = User.objects.create_user(username='payee00001')
        Profile.objects.create(user=payee)
        Key.objects.create(owner=payee, type_id=KeyType.BANKING_DETAILS_ID, value='payee bank')
        ServiceOfferReferrer.objects.create(offer=self.offer, referrer=payee)
        created_result = self.call(offer_sid=self.offer.offer_sid, recipient_sid='payee00001')
        self.assertEqual(created_result.status_code, 200, created_result.data)
        booking = created_result.data['booking']
        bid = booking['id']
        self.assertEqual(booking['recipient_payment_info_snapshot'], 'payee bank')
        created = Booking.objects.get(pk=bid).events.get(kind='created').payload
        self.assertEqual(created['recipient']['sid'], 'payee00001')
        self.assertEqual(created['advance_terms']['version'], 1)
        self.assertIn('При вашей отмене', created['advance_terms']['text'])
        self.assertEqual(self.call('put', user=payee, booking_id=bid, action='approve').status_code, 403)
        self.assertEqual(self.call('put', user=payee, booking_id=bid, action='decline').status_code, 403)
        self.assertEqual(self.call('put', user=payee, booking_id=bid, action='cancel').status_code, 403)
        self.assertEqual(self.call('put', user=payee, booking_id=bid, action='complete').status_code, 403)
        self.assertEqual(self.call('put', user=self.owner, booking_id=bid, action='approve').status_code, 200)
        proof = self.call('put', booking_id=bid, action='proof', media=dict(
            chat_id=123, message_id=901, file_id='proof', file_type='photo')).data['booking']['proof']['id']
        newest = self.call('put', booking_id=bid, action='proof', media=dict(
            chat_id=123, message_id=902, file_id='replacement', file_type='photo')).data['booking']['proof']['id']
        self.assertEqual(self.call('put', user=payee, booking_id=bid,
                                  action='confirm', proof_id=proof).status_code, 409)
        proof = newest
        self.assertEqual(self.call('get', user=self.other, booking_id=bid).status_code, 403)
        from unittest.mock import patch
        with patch.object(Profile, 'tg_data', return_value=[dict(tg_uid=555)]):
            self.assertEqual(self.call('put', user=self.owner, booking_id=bid, action='delivered',
                                      event_id=proof, chat_id=555, message_id=1).status_code, 403)
            self.assertEqual(self.call('put', user=payee, booking_id=bid, action='delivered',
                                      event_id=proof, chat_id=999, message_id=1).status_code, 400)
            self.assertEqual(self.call('put', user=payee, booking_id=bid, action='delivered',
                                      event_id=proof, chat_id=555, message_id=1).status_code, 200)
        for actor in (self.owner, self.client_user, self.other):
            self.assertEqual(self.call('put', user=actor, booking_id=bid,
                                       action='confirm', proof_id=proof).status_code, 403)
        self.assertEqual(self.call('put', user=payee, booking_id=bid, action='confirm', proof_id=proof).status_code, 200)
        self.offer.friend_terms = 'new terms'
        self.offer.advance_amount = Decimal('999')
        self.offer.save(update_fields=('friend_terms', 'advance_amount'))
        Key.objects.filter(owner=payee, type_id=KeyType.BANKING_DETAILS_ID).update(value='changed bank')
        detail = self.call('get', user=self.client_user, booking_id=bid).data['booking']
        self.assertEqual(detail['recipient_payment_info_snapshot'], 'payee bank')
        self.assertEqual(detail['amount_suggested'], '120.50')
        self.assertEqual(detail['friend_terms'], '')
        self.assertEqual(detail['advance_terms']['text'],
            'При вашей отмене аванс остаётся получателю. При оказании услуги он учитывается в оплате. '
            'Если отменит исполнитель, получатель должен вернуть аванс.')
        reopened = self.call(offer_sid=self.offer.offer_sid).data['booking']
        self.assertEqual(reopened['id'], bid)
        self.assertEqual(str(reopened['recipient']['uuid']), str(payee.profile.uuid))
        self.assertEqual(reopened['recipient_payment_info_snapshot'], 'payee bank')
        self.assertEqual(self.call('put', user=self.owner, booking_id=bid, action='complete').status_code, 200)

    def test_recipient_inbox_isolated_legacy_fallback_and_ack_boundary(self):
        first = User.objects.create_user(username='refone0001')
        second = User.objects.create_user(username='reftwo0001')
        for user, bank in ((first, 'one bank'), (second, 'two bank')):
            Profile.objects.create(user=user)
            Key.objects.create(owner=user, type_id=KeyType.BANKING_DETAILS_ID, value=bank)
        other_offer = RentalOffer.objects.create(owner=self.owner, kind='service', status='active',
            title='Other', advance_amount='10', price_text='Public')
        ServiceOfferReferrer.objects.create(offer=self.offer, referrer=first)
        ServiceOfferReferrer.objects.create(offer=other_offer, referrer=second)
        self.assertEqual(self.call(user=self.client_user, offer_sid=self.offer.offer_sid,
                                   recipient_sid='refone0001').status_code, 200)
        self.assertEqual(self.call(user=self.other, offer_sid=other_offer.offer_sid,
                                   recipient_sid='reftwo0001').status_code, 200)
        self.assertEqual(self.call(user=self.other, offer_sid=self.offer.offer_sid,
                                  recipient_sid='reftwo0001').status_code, 400)
        self.assertEqual(self.call(user=self.owner, offer_sid=self.offer.offer_sid,
                                  recipient_sid='refone0001').status_code, 403)
        inbox = self.call('get', user=first, direction='recipient')
        self.assertEqual(inbox.status_code, 200)
        self.assertEqual(inbox.data['total'], 1)
        self.assertEqual(self.call('get', user=second, direction='recipient',
                                   offer_sid=self.offer.offer_sid).data['total'], 0)
        for index in range(5):
            customer = User.objects.create_user(username='pageclient%s' % index)
            Profile.objects.create(user=customer)
            Booking.objects.create(offer=self.offer, requester=customer, recipient=first,
                amount_suggested='10', recipient_payment_info_snapshot='private', status='confirmed')
        page = self.call('get', user=first, direction='recipient', offer_sid=self.offer.offer_sid)
        next_page = self.call('get', user=first, direction='recipient', offer_sid=self.offer.offer_sid, page=1)
        self.assertEqual(page.data['total'], 6)
        self.assertTrue(page.data['has_next'])
        self.assertEqual(len(next_page.data['bookings']), 1)
        self.assertFalse({b['id'] for b in page.data['bookings']} & {b['id'] for b in next_page.data['bookings']})
        self.assertNotIn('private', str(page.data))
        legacy = Booking.objects.create(offer=self.offer, requester=self.other,
            amount_suggested='10', recipient_payment_info_snapshot='legacy', status='confirmed')
        self.assertEqual(self.call('get', user=self.owner, direction='recipient',
                                   offer_sid=self.offer.offer_sid).data['total'], 1)
        self.assertEqual(self.call('put', user=first, booking_id=legacy.pk, action='delivered',
                                   event_id=1, chat_id=1, message_id=1).status_code, 403)
        Key.objects.filter(owner=first, type_id=KeyType.BANKING_DETAILS_ID).delete()
        another = User.objects.create_user(username='newclient1')
        Profile.objects.create(user=another)
        self.assertEqual(self.call(user=another, offer_sid=self.offer.offer_sid,
                                   recipient_sid='refone0001').status_code, 400)

    def test_complete_is_owner_only_idempotent_and_terminal(self):
        booking = self.create()
        self.assertEqual(self.call('put', user=self.owner, booking_id=booking['id'], action='complete').status_code, 400)
        proof = self.call('put', booking_id=booking['id'], action='proof', media=dict(
            chat_id=123, message_id=77, file_id='saved', file_type='photo')).data['booking']['proof']['id']
        self.assertEqual(self.call('put', user=self.owner, booking_id=booking['id'], action='confirm', proof_id=proof).status_code, 200)
        self.assertEqual(self.call('put', booking_id=booking['id'], action='complete').status_code, 403)
        self.assertEqual(self.call('put', user=self.owner, booking_id=booking['id'], action='complete').status_code, 200)
        self.assertEqual(self.call('put', user=self.owner, booking_id=booking['id'], action='complete').status_code, 200)
        saved = Booking.objects.get(pk=booking['id'])
        self.assertEqual(saved.status, 'completed')
        self.assertEqual(saved.events.filter(kind='complete').count(), 1)
        for actor in (self.owner, self.client_user):
            self.assertEqual(self.call('put', user=actor, booking_id=booking['id'], action='cancel').status_code, 400)
        self.assertEqual(self.call('put', user=self.owner, booking_id=booking['id'], action='confirm', proof_id=proof).status_code, 400)
        self.assertEqual(self.call('get', history='history', offer_sid=self.offer.offer_sid).data['bookings'][0]['id'], booking['id'])
        self.assertEqual(self.call('get', offer_sid=self.offer.offer_sid).data['total'], 0)
        self.assertEqual(ServiceBookingCounter.objects.get(owner=self.owner).confirmed_count, 1)
        self.assertEqual(self.call('put', booking_id=booking['id'], action='proof', media=dict(
            chat_id=123, message_id=78, file_id='late', file_type='photo')).status_code, 400)



# Separate connections exercise PostgreSQL row locks, not mocked sequential requests.
from django.test import TransactionTestCase
from django.db import connections
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier


@override_settings(TELEGRAM_BOT_TOKEN='service-test')
class ServiceBookingConcurrencyTests(TransactionTestCase):
    setUp = ServiceBookingTests.setUp
    call = ServiceBookingTests.call
    create = ServiceBookingTests.create

    def parallel(self, calls):
        barrier = Barrier(len(calls))
        def run(data):
            try:
                barrier.wait(timeout=10)
                method, user, values = data
                values = dict(values, tg_token='service-test', user_uuid=str(user.profile.uuid))
                response = getattr(APIClient(), method)('/api/service/booking/', values, format='json')
                return response.status_code, response.data
            finally:
                connections.close_all()
        with ThreadPoolExecutor(max_workers=len(calls)) as pool:
            return list(pool.map(run, calls))

    def test_concurrent_create_confirm_and_cancel(self):
        results = self.parallel([('post', self.client_user, dict(offer_sid=self.offer.offer_sid))] * 2)
        self.assertEqual([r[0] for r in results], [200, 200])
        bid = results[0][1]['booking']['id']
        self.assertEqual(results[1][1]['booking']['id'], bid)
        self.assertEqual(self.call('put', user=self.owner, booking_id=bid, action='approve').status_code, 200)
        proof = self.call('put', booking_id=bid, action='proof', media=dict(
            file_id='saved', file_type='photo', chat_id=123, message_id=10)).data['booking']['proof']['id']
        confirm = ('put', self.owner, dict(booking_id=bid, action='confirm', proof_id=proof))
        self.assertEqual([r[0] for r in self.parallel([confirm, confirm])], [200, 200])
        self.assertEqual(ServiceBookingCounter.objects.get(owner=self.owner).confirmed_count, 1)
        results = self.parallel([confirm, ('put', self.client_user, dict(booking_id=bid, action='cancel'))])
        self.assertIn(results[0][0], (200, 400))
        self.assertEqual(results[1][0], 200)
        self.assertEqual(Booking.objects.get(pk=bid).status, 'cancelled')
        self.assertEqual(ServiceBookingCounter.objects.get(owner=self.owner).confirmed_count, 1)

    def test_concurrent_approval_decision_and_cancel_are_terminal(self):
        first = self.call(offer_sid=self.offer.offer_sid).data['booking']['id']
        decisions = self.parallel([
            ('put', self.owner, dict(booking_id=first, action='approve')),
            ('put', self.owner, dict(booking_id=first, action='decline'))])
        self.assertEqual(sum(status == 200 for status, _ in decisions), 1)
        saved = Booking.objects.get(pk=first)
        self.assertIn(saved.status, ('awaiting_payment', 'declined'))
        self.assertEqual(saved.events.filter(kind__in=('approve', 'decline')).count(), 1)

        second = self.call(user=self.other, offer_sid=self.offer.offer_sid).data['booking']['id']
        race = self.parallel([
            ('put', self.owner, dict(booking_id=second, action='approve')),
            ('put', self.other, dict(booking_id=second, action='cancel'))])
        self.assertEqual(Booking.objects.get(pk=second).status, 'cancelled')
        saved = Booking.objects.get(pk=second)
        proof = self.call(user=self.other, method='put', booking_id=second, action='proof', media=dict(
            file_id='late', file_type='photo', chat_id=123, message_id=999))
        self.assertEqual(proof.status_code, 200 if saved.events.filter(kind='approve').exists() else 400)

    def test_concurrent_two_booking_confirmations_share_counter(self):
        calls = []
        for actor in (self.client_user, self.other):
            bid = self.create(user=actor)['id']
            proof = self.call('put', user=actor, booking_id=bid, action='proof', media=dict(
                file_id='saved', file_type='photo', chat_id=123, message_id=bid)).data['booking']['proof']['id']
            calls.append(('put', self.owner, dict(booking_id=bid, action='confirm', proof_id=proof)))
        self.assertEqual([r[0] for r in self.parallel(calls)], [200, 200])
        self.assertEqual(ServiceBookingCounter.objects.get(owner=self.owner).confirmed_count, 2)

    def test_recipient_concurrent_confirmations_credit_executor_and_cancel_is_terminal(self):
        payee = User.objects.create_user(username='payee00001')
        Profile.objects.create(user=payee)
        Key.objects.create(owner=payee, type_id=KeyType.BANKING_DETAILS_ID, value='payee bank')
        ServiceOfferReferrer.objects.create(offer=self.offer, referrer=payee)
        confirmations = []
        third = User.objects.create_user(username='thirdclient')
        Profile.objects.create(user=third)
        for index, customer in enumerate((self.client_user, self.other, third)):
            booking = self.create(user=customer, recipient_sid=payee.username)
            proof = self.call('put', user=customer, booking_id=booking['id'], action='proof', media=dict(
                file_id='saved', file_type='photo', chat_id=123, message_id=100 + index)).data['booking']['proof']['id']
            confirmations.append(('put', payee, dict(booking_id=booking['id'], action='confirm', proof_id=proof)))
        self.assertEqual([r[0] for r in self.parallel(confirmations[:2])], [200, 200])
        self.assertEqual(ServiceBookingCounter.objects.get(owner=self.owner).confirmed_count, 2)
        self.assertFalse(ServiceBookingCounter.objects.filter(owner=payee).exists())
        bid = confirmations[2][2]['booking_id']
        results = self.parallel([confirmations[2], ('put', third, dict(booking_id=bid, action='cancel'))])
        self.assertIn(results[0][0], (200, 400))
        self.assertEqual(results[1][0], 200)
        saved = Booking.objects.get(pk=bid)
        self.assertEqual(saved.status, 'cancelled')
        self.assertEqual(ServiceBookingCounter.objects.get(owner=self.owner).confirmed_count,
                         2 + saved.events.filter(kind='confirm').count())

    def test_concurrent_cancel_and_upload_never_revives(self):
        bid = self.create()['id']
        results = self.parallel([
            ('put', self.client_user, dict(booking_id=bid, action='cancel')),
            ('put', self.client_user, dict(booking_id=bid, action='proof', media=dict(
                file_id='saved', file_type='photo', chat_id=123, message_id=1)))])
        self.assertEqual([r[0] for r in results], [200, 200])
        booking = Booking.objects.get(pk=bid)
        self.assertEqual(booking.status, 'cancelled')
        self.assertEqual(booking.events.filter(kind='proof').count(), 1)

    def test_concurrent_complete_and_cancel_never_reopens(self):
        bid = self.create()['id']
        proof = self.call('put', booking_id=bid, action='proof', media=dict(
            file_id='saved', file_type='photo', chat_id=123, message_id=bid)).data['booking']['proof']['id']
        self.call('put', user=self.owner, booking_id=bid, action='confirm', proof_id=proof)
        complete = ('put', self.owner, dict(booking_id=bid, action='complete'))
        cancel = ('put', self.client_user, dict(booking_id=bid, action='cancel'))
        results = self.parallel([complete, cancel])
        self.assertEqual(sorted(r[0] for r in results), [200, 400])
        self.assertIn(Booking.objects.get(pk=bid).status, ('completed', 'cancelled'))
        bid = self.create()['id']
        proof = self.call('put', booking_id=bid, action='proof', media=dict(
            file_id='saved', file_type='photo', chat_id=123, message_id=bid)).data['booking']['proof']['id']
        self.call('put', user=self.owner, booking_id=bid, action='confirm', proof_id=proof)
        complete = ('put', self.owner, dict(booking_id=bid, action='complete'))
        self.assertEqual([r[0] for r in self.parallel([complete, complete])], [200, 200])
        self.assertEqual(Booking.objects.get(pk=bid).events.filter(kind='complete').count(), 1)
