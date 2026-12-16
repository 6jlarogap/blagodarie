from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient
from django.contrib.auth.models import User
from django.test import TestCase
from unittest.mock import patch
import json
import io
from urllib.parse import parse_qs, urlsplit

from contact.models import CurrentState
from .models import Offer, Oauth, Profile, RentalOffer, ServiceBooking, ServiceOfferReferrer, TelegramApiMixin, TgDesc, TgGroup


class ServiceMapTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.viewer = User.objects.create_user(username='map-viewer')
        self.viewer_profile = Profile.objects.create(user=self.viewer)
        self.owner = User.objects.create_user(username='map-owner', first_name='Owner')
        Profile.objects.create(user=self.owner)
        self.token = Token.objects.create(user=self.viewer)

    def offer(self, owner=None, **values):
        return RentalOffer.objects.create(
            owner=owner or self.owner,
            kind=values.pop('kind', RentalOffer.KIND_SERVICE),
            status=values.pop('status', RentalOffer.STATUS_ACTIVE),
            title=values.pop('title', 'Service'),
            **values,
        )

    def get(self, **params):
        return self.client.get('/api/service/map/', params)

    def authenticate(self):
        self.client.credentials(HTTP_AUTHORIZATION='Token ' + self.token.key)

    def test_group_dataset_only_contains_members_and_directed_trust_and_mistrust(self):
        group = TgGroup.objects.create(chat_id=-123, title='Group', type='group')
        member = Oauth.objects.create(user=self.owner, provider=Oauth.PROVIDER_TELEGRAM, uid='group-owner')
        member.groups.add(group)
        other = User.objects.create_user(username='group-other')
        Profile.objects.create(user=other, latitude=0, longitude=0)
        Oauth.objects.create(user=other, provider=Oauth.PROVIDER_TELEGRAM, uid='group-other').groups.add(group)
        third = User.objects.create_user(username='group-third')
        Profile.objects.create(user=third, latitude=91, longitude=0)
        Oauth.objects.create(user=third, provider=Oauth.PROVIDER_TELEGRAM, uid='group-third').groups.add(group)
        CurrentState.objects.create(user_from=self.owner, user_to=other, attitude=CurrentState.TRUST)
        CurrentState.objects.create(user_from=other, user_to=self.owner, attitude=CurrentState.TRUST)
        CurrentState.objects.create(user_from=third, user_to=self.owner, attitude=CurrentState.MISTRUST)
        CurrentState.objects.create(user_from=other, user_to=third, attitude=CurrentState.ACQ)
        CurrentState.objects.create(user_from=self.viewer, user_to=self.owner, attitude=CurrentState.TRUST)
        self.assertEqual(self.client.get('/api/group/map/', {'chat_id': -123}).status_code, 401)
        self.authenticate()
        self.assertEqual(self.client.get('/api/group/map/', {'chat_id': -123}).status_code, 403)
        self.assertEqual(self.client.get('/api/group/map/', {'scope': 'source', 'chat_id': -123}).status_code, 403)
        self.assertEqual(self.client.get('/api/group/map/', {'scope': 'mine'}).data['nodes'], [])
        self.client.force_authenticate(other)
        result = self.client.get('/api/group/map/', {'scope': 'source', 'chat_id': -123})
        self.assertEqual(result.status_code, 200)
        nodes = {node['id']: node for node in result.data['nodes']}
        self.assertEqual(set(nodes), {self.owner.pk, other.pk, third.pk})
        self.assertIsNone(nodes[self.owner.pk]['latitude'])
        self.assertIsNone(nodes[third.pk]['latitude'])
        self.assertEqual((nodes[other.pk]['latitude'], nodes[other.pk]['longitude']), (0, 0))
        self.assertEqual({(link['source'], link['target'], link['attitude']) for link in result.data['links']},
                         {(self.owner.pk, other.pk, CurrentState.TRUST),
                          (other.pk, self.owner.pk, CurrentState.TRUST),
                          (third.pk, self.owner.pk, CurrentState.MISTRUST)})
        self.assertEqual(self.client.get('/api/group/map/', {'chat_id': '9999999999999999999'}).status_code, 400)

    def test_group_offers_filter_members_and_keep_visibility_and_activity(self):
        group = TgGroup.objects.create(chat_id=-123, title='Group', type='group')
        Oauth.objects.create(user=self.owner, provider=Oauth.PROVIDER_TELEGRAM, uid='group-offers').groups.add(group)
        service = self.offer(latitude=1, longitude=2)
        rental = self.offer(kind=RentalOffer.KIND_RENTAL, latitude=2, longitude=3)
        self.offer(owner=self.viewer, latitude=3, longitude=4)
        self.offer(status=RentalOffer.STATUS_DRAFT, latitude=4, longitude=5)
        self.offer(visibility=RentalOffer.VISIBILITY_PRIVATE, latitude=5, longitude=6)
        self.authenticate()
        result = self.get(group_chat_id='-123')
        self.assertEqual(result.status_code, 200)
        self.assertEqual({row['offer_sid'] for row in result.data['offers']}, {service.offer_sid, rental.offer_sid})
        self.assertEqual({row['kind'] for row in result.data['offers']}, {RentalOffer.KIND_SERVICE, RentalOffer.KIND_RENTAL})

    def test_group_legacy_offers_paginate_with_rentals_and_keep_public_rules(self):
        group = TgGroup.objects.create(chat_id=-123, title='Group', type='group')
        Oauth.objects.create(user=self.owner, provider=Oauth.PROVIDER_TELEGRAM, uid='legacy-owner').groups.add(group)
        rental = self.offer(latitude=1, longitude=2)
        legacy = Offer.objects.create(owner=self.owner, question='Trip', latitude=0, longitude=0)
        Offer.objects.create(owner=self.owner, question='Closed', latitude=0, longitude=0, closed_timestamp=1)
        Offer.objects.create(owner=self.owner, question='Missing')
        Offer.objects.create(owner=self.owner, question='Invalid', latitude=91, longitude=0)
        Offer.objects.create(owner=self.viewer, question='Outsider', latitude=0, longitude=0)
        self.authenticate()
        with patch('users.service_maps.ServiceMapAPI.page_size', 1):
            first = self.get(group_chat_id='-123').data
            self.assertEqual(first['offers'][0]['offer_sid'], rental.offer_sid)
            self.assertEqual(first['next_page'], 1)
            second = self.get(group_chat_id='-123', page=1).data
            self.assertEqual(second['offers'], [dict(kind='offer', uuid=str(legacy.uuid), title='Trip', latitude=0, longitude=0)])
            self.assertIsNone(second['next_page'])
        bounded = self.get(group_chat_id='-123', south=0.5, north=2, west=1, east=3).data
        self.assertEqual(len(bounded['offers']), 1)
        self.assertNotIn('offer', {row.get('kind') for row in self.get().data['offers']})

    def test_auth_and_authenticated_user_over_forged_uuid(self):
        offer = self.offer(visibility=RentalOffer.VISIBILITY_TRUSTED, latitude=0, longitude=0)
        CurrentState.objects.create(user_from=self.viewer, user_to=self.owner, attitude=CurrentState.TRUST)
        self.assertEqual(self.get(user_uuid=str(self.viewer_profile.uuid)).status_code, 401)
        self.authenticate()
        response = self.get(user_uuid='forged-user-uuid')
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual([row['offer_sid'] for row in response.data['offers']], [offer.offer_sid])
        self.assertEqual(set(response.data['offers'][0]), {
            'offer_sid', 'title', 'advance_amount', 'address', 'latitude', 'longitude', 'photo_url'})


    def test_map_popup_uses_only_first_photo_thumbnail(self):
        offer = self.offer(title='Photo proposal', latitude=10, longitude=20)
        video = TgDesc.objects.create(message_id=1, chat_id=-1, file_id='video-secret', file_type='video')
        first_photo = TgDesc.objects.create(message_id=2, chat_id=-1, file_id='photo-secret-1', file_type='photo')
        later_photo = TgDesc.objects.create(message_id=3, chat_id=-1, file_id='photo-secret-2', file_type='photo')
        offer.tgdesc.add(video, first_photo, later_photo)
        self.authenticate()

        response = self.get(offer_sid=offer.offer_sid)
        self.assertEqual(response.status_code, 200)
        row = response.data['selected_offer']
        self.assertTrue(row['photo_url'])
        self.assertIn('/api/rental/media/%s/thumbnail/' % first_photo.pk, row['photo_url'])
        self.assertNotIn('/api/rental/media/%s/thumbnail/' % later_photo.pk, row['photo_url'])
        self.assertEqual(parse_qs(urlsplit(row['photo_url']).query), {
            'offer_sid': [offer.offer_sid], 'user_uuid': [str(self.viewer_profile.uuid)]})
        self.assertNotIn('photo-secret', row['photo_url'])
        self.assertEqual(response.data['offers'][0]['photo_url'], row['photo_url'])
        self.assertEqual(set(row), {'offer_sid', 'title', 'advance_amount', 'address', 'latitude', 'longitude', 'photo_url'})

    def test_visibility_kind_mistrust_and_active_only(self):
        public = self.offer(latitude=10, longitude=20)
        trusted = self.offer(title='Trusted', visibility=RentalOffer.VISIBILITY_TRUSTED, latitude=11, longitude=21)
        private = self.offer(title='Private', visibility=RentalOffer.VISIBILITY_PRIVATE, latitude=12, longitude=22)
        rental = self.offer(title='Rental', kind=RentalOffer.KIND_RENTAL, latitude=13, longitude=23)
        draft = self.offer(title='Draft', status=RentalOffer.STATUS_DRAFT, latitude=14, longitude=24)
        CurrentState.objects.create(user_from=self.viewer, user_to=self.owner, attitude=CurrentState.TRUST)
        self.authenticate()
        rows = self.get().data['offers']
        self.assertEqual({row['offer_sid'] for row in rows}, {public.offer_sid, trusted.offer_sid})
        self.assertNotIn(private.offer_sid, {row['offer_sid'] for row in rows})
        self.assertNotIn(rental.offer_sid, {row['offer_sid'] for row in rows})
        self.assertNotIn(draft.offer_sid, {row['offer_sid'] for row in rows})
        CurrentState.objects.create(user_from=self.owner, user_to=self.viewer, attitude=CurrentState.MISTRUST)
        self.assertEqual(self.get().data['offers'], [])

    def test_missing_and_zero_coordinates(self):
        missing = self.offer(title='No location')
        zero = self.offer(title='Zero', latitude=0, longitude=0)
        invalid_latitude = self.offer(title='Invalid latitude', latitude=91, longitude=0)
        invalid_longitude = self.offer(title='Invalid longitude', latitude=0, longitude=181)
        infinite = self.offer(title='Infinite', latitude=float('inf'), longitude=0)
        self.authenticate()
        response = self.get(offer_sid=missing.offer_sid)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['selected_offer'], dict(
            offer_sid=missing.offer_sid, title='No location', advance_amount='', address='',
            latitude=None, longitude=None, photo_url='', location_missing=True))
        self.assertEqual([row['offer_sid'] for row in response.data['offers']], [zero.offer_sid])
        for invalid in (invalid_latitude, invalid_longitude, infinite):
            response = self.get(offer_sid=invalid.offer_sid)
            self.assertIsNone(response.data['selected_offer']['latitude'])
            self.assertIsNone(response.data['selected_offer']['longitude'])
            self.assertTrue(response.data['selected_offer']['location_missing'])
        response = self.get(offer_sid=zero.offer_sid)
        self.assertEqual(response.data['selected_offer']['latitude'], 0)
        self.assertEqual(response.data['selected_offer']['longitude'], 0)

    def test_bounds_validate_all_values_and_support_antimeridian(self):
        inside = self.offer(title='East', latitude=0, longitude=175)
        also_inside = self.offer(title='West', latitude=0, longitude=-175)
        outside = self.offer(title='Middle', latitude=0, longitude=0)
        self.authenticate()
        for bounds in (
            {'south': '0'},
            {'south': 'nan', 'west': '0', 'north': '1', 'east': '1'},
            {'south': '-91', 'west': '0', 'north': '1', 'east': '1'},
            {'south': '2', 'west': '0', 'north': '1', 'east': '1'},
        ):
            self.assertEqual(self.get(**bounds).status_code, 400, bounds)
        response = self.get(south='-1', west='170', north='1', east='-170')
        self.assertEqual({row['offer_sid'] for row in response.data['offers']},
                         {inside.offer_sid, also_inside.offer_sid})
        self.assertNotIn(outside.offer_sid, {row['offer_sid'] for row in response.data['offers']})

    def test_selected_invisible_or_invalid_sid_and_pages(self):
        hidden = self.offer(visibility=RentalOffer.VISIBILITY_PRIVATE, latitude=1, longitude=1)
        self.authenticate()
        self.assertEqual(self.get(offer_sid=hidden.offer_sid).status_code, 404)
        self.assertEqual(self.get(offer_sid='bad').status_code, 400)
        self.assertEqual(self.get(offer_sid='').status_code, 400)
        self.assertEqual(self.get(page='922337203685477581').status_code, 400)
        offers = [self.offer(title='Page %02d' % n, latitude=1, longitude=1) for n in range(52)]
        first = self.get()
        second = self.get(page='1')
        self.assertEqual(first.status_code, 200)
        self.assertEqual(first.data['page'], 0)
        self.assertEqual(first.data['next_page'], 1)
        self.assertEqual(second.data['page'], 1)
        self.assertIsNone(second.data['next_page'])
        first_ids = [row['offer_sid'] for row in first.data['offers']]
        second_ids = [row['offer_sid'] for row in second.data['offers']]
        self.assertEqual(len(first_ids), 50)
        self.assertEqual(len(second_ids), 2)
        self.assertFalse(set(first_ids) & set(second_ids))
        self.assertEqual(first_ids + second_ids, [offer.offer_sid for offer in sorted(offers, key=lambda o: o.pk)])


class ServiceParticipantsTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.owner = self.user('participant-owner')
        self.viewer = self.user('participant-viewer')
        self.peer = self.user('participant-peer')
        self.outsider = self.user('participant-outsider')
        self.offer = RentalOffer.objects.create(owner=self.owner, kind='service', status='paused',
                                               visibility=RentalOffer.VISIBILITY_PRIVATE,
                                               title='Private service', address='Public address',
                                               latitude=0, longitude=0, advance_amount='12.00')
        self.viewer_booking = self.booking(self.viewer)
        self.peer_booking = self.booking(self.peer, latitude=22, longitude=33)
        self.token = Token.objects.create(user=self.viewer)

    def user(self, username):
        user = User.objects.create_user(username=username, first_name=username)
        Profile.objects.create(user=user, latitude=55, longitude=66)
        return user

    def booking(self, requester, status='confirmed', latitude=None, longitude=None):
        return ServiceBooking.objects.create(
            offer=self.offer if hasattr(self, 'offer') else RentalOffer.objects.create(
                owner=self.owner, kind='service', title='Service'),
            requester=requester, recipient=self.owner, amount_suggested='12.00',
            recipient_payment_info_snapshot='BANK-SENTINEL', status=status,
            meeting_latitude=latitude, meeting_longitude=longitude)

    def auth(self, user=None):
        token = self.token if user in (None, self.viewer) else Token.objects.get_or_create(user=user)[0]
        self.client.credentials(HTTP_AUTHORIZATION='Token ' + token.key)

    def participants(self, offer=None):
        return self.client.get('/api/service/participants/', {'offer_sid': (offer or self.offer).offer_sid})

    def point_call(self, method, **data):
        return getattr(self.client, method)('/api/service/participant-point/', data, format='json')

    def test_authenticated_identity_membership_and_statuses(self):
        self.assertEqual(self.participants().status_code, 401)
        self.auth()
        result = self.participants()
        self.assertEqual(result.status_code, 200, result.data)
        self.assertEqual(result.data['offer']['offer_sid'], self.offer.offer_sid)
        self.assertFalse(result.data['viewer_is_executor'])
        self.assertFalse(result.data['viewer_has_point'])
        self.assertEqual({node['id'] for node in result.data['participants']},
                         {self.owner.pk, self.viewer.pk, self.peer.pk})
        self.assertTrue(all('meeting_point' not in node for node in result.data['participants']))
        self.assertNotIn('BANK-SENTINEL', repr(result.data))
        self.assertTrue(all(set(node) == {'id', 'uuid', 'first_name', 'photo', 'gender',
                                         'is_executor', 'is_viewer'}
                            for node in result.data['participants']))

        forged = self.client.get('/api/service/participants/', {
            'offer_sid': self.offer.offer_sid, 'user_uuid': str(self.outsider.profile.uuid)})
        self.assertEqual(forged.data['participants'][1]['uuid'], str(self.viewer.profile.uuid))
        self.assertTrue(forged.data['participants'][1]['is_viewer'])
        self.assertFalse(any(node['uuid'] == str(self.outsider.profile.uuid)
                             for node in forged.data['participants']))
        self.auth(self.owner)
        owner_result = self.participants()
        self.assertEqual(owner_result.status_code, 200)
        self.assertTrue(owner_result.data['viewer_is_executor'])
        self.assertEqual(owner_result.data['participants'][2]['meeting_point'], {'latitude': 22.0, 'longitude': 33.0})
        self.assertEqual(self.point_call('put', offer_sid=self.offer.offer_sid, latitude=1, longitude=2).status_code, 403)

        self.auth(self.outsider)
        self.assertEqual(self.participants().status_code, 403)

        ServiceOfferReferrer.objects.create(offer=self.offer, referrer=self.outsider)
        self.assertEqual(self.participants().status_code, 403)
        for status in ('awaiting_approval', 'awaiting_payment', 'payment_proof_submitted',
                       'cancelled', 'expired', 'completed'):
            booking = self.booking(self.outsider, status=status)
            self.assertEqual(self.participants().status_code, 403, status)
            booking.delete()


    def test_participant_offer_photo_stays_behind_booking_gate(self):
        video = TgDesc.objects.create(message_id=1, chat_id=-1, file_id='video-secret', file_type='video')
        photo = TgDesc.objects.create(message_id=2, chat_id=-1, file_id='private-photo-secret', file_type='photo')
        self.offer.tgdesc.add(video, photo)
        self.auth(self.outsider)
        denied = self.participants()
        self.assertEqual(denied.status_code, 403)
        self.assertNotIn('offer', denied.data)

        self.auth()
        allowed = self.participants()
        self.assertEqual(allowed.status_code, 200)
        self.assertIn('/api/rental/media/%s/thumbnail/' % photo.pk, allowed.data['offer']['photo_url'])
        self.assertNotIn('private-photo-secret', allowed.data['offer']['photo_url'])

    def test_links_are_directed_non_mirrored_and_keep_isolated_nodes(self):
        isolated = self.user('participant-isolated')
        self.booking(isolated)
        CurrentState.objects.create(user_from=self.viewer, user_to=self.peer, attitude=CurrentState.TRUST)
        CurrentState.objects.create(user_from=self.peer, user_to=self.viewer, attitude=CurrentState.TRUST,
                                    is_reverse=True)
        CurrentState.objects.create(user_from=self.owner, user_to=self.peer, attitude=CurrentState.MISTRUST)
        CurrentState.objects.create(user_from=self.outsider, user_to=self.viewer, attitude=CurrentState.TRUST)
        self.auth()
        result = self.participants()
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.data['links'], [
            dict(source=self.viewer.pk, target=self.peer.pk, attitude=CurrentState.TRUST),
            dict(source=self.owner.pk, target=self.peer.pk, attitude=CurrentState.MISTRUST),
        ])
        self.assertEqual(len(result.data['participants']), 4)
        self.assertNotIn(isolated.pk, {link[edge] for link in result.data['links']
                                      for edge in ('source', 'target')})

    def test_point_publish_validation_delete_and_current_booking_scope(self):
        self.auth()
        published = self.point_call('put', offer_sid=self.offer.offer_sid, latitude=0, longitude=-180)
        self.assertEqual(published.status_code, 200, published.data)
        for values in ({'latitude': None, 'longitude': 2}, {'latitude': True, 'longitude': 2},
                       {'latitude': 91, 'longitude': 2},
                       {'latitude': 10**400, 'longitude': 2},
                       {'latitude': -(10**400), 'longitude': 2},
                       {'latitude': 1}, {'latitude': 1, 'longitude': 181}):
            response = self.point_call('put', offer_sid=self.offer.offer_sid, **values)
            self.assertEqual(response.status_code, 400, values)
        nan_response = self.client.put('/api/service/participant-point/',
                                       data='{"offer_sid":"%s","latitude":NaN,"longitude":2}' % self.offer.offer_sid,
                                       content_type='application/json')
        self.assertEqual(nan_response.status_code, 400)
        self.viewer_booking.refresh_from_db()
        self.assertEqual((self.viewer_booking.meeting_latitude, self.viewer_booking.meeting_longitude), (0, -180))
        self.assertEqual(published.data['point'], {'latitude': 0.0, 'longitude': -180.0})
        roster = self.participants().data
        self.assertTrue(roster['viewer_has_point'])
        self.assertEqual([n.get('meeting_point') for n in roster['participants'] if n['id'] == self.peer.pk],
                         [{'latitude': 22.0, 'longitude': 33.0}])
        deleted = self.point_call('delete', offer_sid=self.offer.offer_sid)
        self.assertEqual(deleted.status_code, 200)
        self.assertIsNone(deleted.data['point'])
        roster_after_delete = self.participants().data
        self.assertFalse(roster_after_delete['viewer_has_point'])
        self.assertTrue(all('meeting_point' not in node for node in roster_after_delete['participants']))
        other_offer = RentalOffer.objects.create(owner=self.owner, kind='service', title='Other')
        self.assertEqual(self.point_call('put', offer_sid=other_offer.offer_sid, latitude=1, longitude=2).status_code, 403)

    def test_cancelled_peer_disappears_and_new_booking_has_no_old_point(self):
        self.auth(self.owner)
        self.peer_booking.status = 'cancelled'
        self.peer_booking.save(update_fields=('status',))
        result = self.participants()
        self.assertEqual({n['id'] for n in result.data['participants']}, {self.owner.pk, self.viewer.pk})
        replacement = self.booking(self.peer)
        self.assertIsNone(replacement.meeting_latitude)
        self.assertNotIn('meeting_point', next(n for n in self.participants().data['participants'] if n['id'] == self.peer.pk))
        self.auth()
        self.assertEqual(self.participants().status_code, 200)
        self.viewer_booking.status = 'cancelled'
        self.viewer_booking.save(update_fields=('status',))
        self.assertEqual(self.participants().status_code, 403)

class ServiceOfferSendTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.viewer = User.objects.create_user(username='send-viewer')
        Profile.objects.create(user=self.viewer)
        self.owner = User.objects.create_user(username='send-owner')
        Profile.objects.create(user=self.owner)
        self.offer = RentalOffer.objects.create(
            owner=self.owner, kind=RentalOffer.KIND_SERVICE, status=RentalOffer.STATUS_ACTIVE,
            visibility=RentalOffer.VISIBILITY_AUTHENTICATED, title='<Offer & title>',
            advance_amount='19.00', description_text='A <useful> description')
        self.token = Token.objects.create(user=self.viewer)

    def authenticate(self):
        self.client.credentials(HTTP_AUTHORIZATION='Token ' + self.token.key)

    def test_authenticated_send_uses_only_viewer_and_escapes_summary(self):
        self.authenticate()
        Oauth.objects.create(user=self.viewer, provider=Oauth.PROVIDER_TELEGRAM, uid='12345')
        with patch('users.service_maps.ServiceOfferSendAPI.send_to_telegram', return_value=True) as send:
            response = self.client.post('/api/service/send/', {
                'offer_sid': self.offer.offer_sid, 'user_uuid': 'forged',
                'chat_id': 'forged', 'recipient': 'forged',
            }, format='json')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data, {'sent': True})
        args, kwargs = send.call_args
        self.assertEqual(kwargs['user'], self.viewer)
        self.assertIn('&lt;Offer &amp; title&gt;', args[0])
        self.assertIn('A &lt;useful&gt; description', args[0])
        self.assertEqual(kwargs['options']['reply_markup']['inline_keyboard'][0][0]['callback_data'],
                         'svc:open:' + self.offer.offer_sid)

    def test_send_requires_auth_identity_valid_sid_and_visible_active_offer(self):
        self.assertEqual(self.client.post('/api/service/send/', {'offer_sid': self.offer.offer_sid}).status_code, 401)
        self.authenticate()
        for payload in ([], {'offer_sid': None}, {'offer_sid': ['SERVICE0001']}):
            self.assertEqual(self.client.post('/api/service/send/', payload, format='json').status_code, 400)
        for sid in ('bad', ''):
            self.assertEqual(self.client.post('/api/service/send/', {'offer_sid': sid}, format='json').status_code, 400)
        self.assertEqual(self.client.post('/api/service/send/', {'offer_sid': 'NOTFOUND01'}, format='json').status_code, 404)
        Oauth.objects.create(user=self.viewer, provider=Oauth.PROVIDER_TELEGRAM, uid='12345')
        self.offer.status = RentalOffer.STATUS_PAUSED
        self.offer.save(update_fields=['status'])
        self.assertEqual(self.client.post('/api/service/send/', {'offer_sid': self.offer.offer_sid}, format='json').status_code, 404)
        self.offer.status = RentalOffer.STATUS_ACTIVE
        self.offer.visibility = RentalOffer.VISIBILITY_TRUSTED
        self.offer.save(update_fields=['status', 'visibility'])
        self.assertEqual(self.client.post('/api/service/send/', {'offer_sid': self.offer.offer_sid}, format='json').status_code, 404)
        CurrentState.objects.create(user_from=self.viewer, user_to=self.owner, attitude=CurrentState.TRUST)
        with patch('users.service_maps.ServiceOfferSendAPI.send_to_telegram', return_value=True):
            self.assertEqual(self.client.post('/api/service/send/', {'offer_sid': self.offer.offer_sid}, format='json').status_code, 200)
        trust = CurrentState.objects.get(user_from=self.viewer, user_to=self.owner)
        trust.attitude = CurrentState.MISTRUST
        trust.save(update_fields=['attitude'])
        self.assertEqual(self.client.post('/api/service/send/', {'offer_sid': self.offer.offer_sid}, format='json').status_code, 404)

    def test_send_requires_linked_identity_and_reports_delivery_failure(self):
        self.authenticate()
        response = self.client.post('/api/service/send/', {'offer_sid': self.offer.offer_sid}, format='json')
        self.assertEqual(response.status_code, 400)
        self.assertIn('Telegram', response.data['detail'])
        Oauth.objects.create(user=self.viewer, provider=Oauth.PROVIDER_TELEGRAM, uid='12345')
        with patch('users.service_maps.ServiceOfferSendAPI.send_to_telegram', return_value=False):
            response = self.client.post('/api/service/send/', {'offer_sid': self.offer.offer_sid}, format='json')
        self.assertEqual(response.status_code, 502)
        self.assertIn('Попробуйте', response.data['detail'])
        with patch('users.service_maps.ServiceOfferSendAPI.send_to_telegram', side_effect=OSError('offline')):
            response = self.client.post('/api/service/send/', {'offer_sid': self.offer.offer_sid}, format='json')
        self.assertEqual(response.status_code, 502)
        self.assertNotIn('offline', response.data['detail'])


class TelegramApiResultTests(TestCase):
    def test_success_requires_valid_telegram_message_results(self):
        helper = TelegramApiMixin()
        url = 'https://api.telegram.org/botTOKEN/sendMessage'
        for payload, expected in (
            ({'ok': True, 'result': {'message_id': 1}}, True),
            ({'ok': False, 'result': {'message_id': 1}}, False),
            ({'ok': True, 'result': {}}, False),
            ({'ok': True, 'result': [{'message_id': 1}]}, False),
        ):
            response = io.BytesIO(json.dumps(payload).encode())
            with patch.object(helper, '_TelegramApiMixin__urlopen', return_value=response):
                self.assertEqual(helper._TelegramApiMixin__make_request(url, {}), expected)
        group_url = url.rsplit('/', 1)[0] + '/sendMediaGroup'
        response = io.BytesIO(b'{"ok":true,"result":[{"message_id":1},{"message_id":2}]}')
        with patch.object(helper, '_TelegramApiMixin__urlopen', return_value=response):
            self.assertTrue(helper._TelegramApiMixin__make_request(group_url, {}))
        response = io.BytesIO(b'{"ok":true,"result":[{"message_id":1},{}]}')
        with patch.object(helper, '_TelegramApiMixin__urlopen', return_value=response):
            self.assertFalse(helper._TelegramApiMixin__make_request(group_url, {}))
        response = io.BytesIO(b'{malformed')
        with patch.object(helper, '_TelegramApiMixin__urlopen', return_value=response):
            self.assertFalse(helper._TelegramApiMixin__make_request(url, {}))
        with patch.object(helper, '_TelegramApiMixin__urlopen', side_effect=OSError('offline')):
            self.assertFalse(helper._TelegramApiMixin__make_request(url, {}))
