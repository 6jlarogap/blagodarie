import json
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from io import BytesIO
from threading import Barrier
from unittest.mock import patch

from django.contrib.auth.models import User
from django.db import close_old_connections, connections
from django.test import TestCase, TransactionTestCase, override_settings, skipUnlessDBFeature
from django.utils import timezone
from rest_framework.test import APIClient

from contact.models import CurrentState

from .models import MeetupAssignment, MeetupEvent, MeetupPersonMark, MeetupPlaceMark, MeetupSuggestion, Oauth, Profile, TgGroup


URL = '/api/group/evening/meetups/'


def participant(group, uid):
    user = User.objects.create_user(username=f'meetup-{uid}')
    Profile.objects.create(user=user, latitude=1, longitude=2)
    Oauth.objects.create(user=user, provider=Oauth.PROVIDER_TELEGRAM, uid=str(uid)).groups.add(group)
    return user


def event_at(group, owner, address):
    return MeetupEvent.objects.create(group=group, owner=owner, address=address,
                                      latitude=1, longitude=2, approved=True, enabled=True)


class MeetupTests(TestCase):
    def setUp(self):
        self.group = TgGroup.objects.create(chat_id=-491, title='Pilot', type='group')
        self.user, self.other, self.host = (participant(self.group, uid) for uid in range(1, 4))
        self.client = APIClient()
        self.client.force_authenticate(self.user)
        self.now = timezone.now()
        self.a = event_at(self.group, self.host, 'A')
        self.b = event_at(self.group, self.other, 'B')

    def test_world_state_lists_events_across_groups_and_keeps_excluded_marks(self):
        organizer = User.objects.create_user(username='world-organizer')
        Profile.objects.create(user=organizer)
        private_group = TgGroup.objects.create(chat_id=-499, title='Private', type='group')
        Oauth.objects.create(user=organizer, provider=Oauth.PROVIDER_TELEGRAM, uid='499').groups.add(private_group)
        private = event_at(private_group, organizer, 'Private event')
        distant = event_at(None, organizer, 'Distant public event')
        MeetupEvent.objects.filter(pk=distant.pk).update(latitude=40, longitude=-73)
        for direction in ('outgoing', 'incoming'):
            blocked = User.objects.create_user(username=f'world-blocked-{direction}')
            Profile.objects.create(user=blocked)
            event_at(None, blocked, direction)
            user_from, user_to = (self.user, blocked) if direction == 'outgoing' else (blocked, self.user)
            CurrentState.objects.create(user_from=user_from, user_to=user_to, attitude=CurrentState.MISTRUST)
        archived = event_at(None, organizer, 'Archived event')
        MeetupEvent.objects.filter(pk=archived.pk).update(archived=True)
        disabled = event_at(None, organizer, 'Disabled event')
        MeetupEvent.objects.filter(pk=disabled.pk).update(enabled=False)
        MeetupPlaceMark.objects.create(user=self.user, event=self.b, excluded=True)

        response = self.client.get(URL, {'scope': 'world'})
        self.assertEqual(response.status_code, 200, response.data)
        events = {event['id']: event for event in response.data['events']}
        self.assertEqual(set(events), {self.a.pk, self.b.pk, distant.pk, private.pk})
        self.assertTrue(events[self.b.pk]['excluded'])
        self.assertEqual(response.data['total_count'], 3)

        owned = event_at(None, self.user, 'My disabled event')
        MeetupEvent.objects.filter(pk=owned.pk).update(enabled=False)
        response = self.client.get(URL, {'scope': 'world', 'action': 'mine'})
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual({event['id'] for event in response.data['events']}, {owned.pk})
        self.assertEqual(response.data['total_count'], 3)

    def test_world_go_requires_saved_point_and_limits_visible_ids_to_radius(self):
        near = event_at(None, self.host, 'Near')
        far = event_at(None, self.host, 'Far')
        MeetupEvent.objects.filter(pk=near.pk).update(latitude=1.44)
        MeetupEvent.objects.filter(pk=far.pk).update(latitude=1.46)

        response = self.post('go', scope='world', participate=True, visible_event_ids=[far.pk])
        self.assertEqual(response.data, {'status': 'no_match', 'assignment': None})
        response = self.post('go', scope='world', participate=True, visible_event_ids=[near.pk, far.pk])
        self.assertEqual(response.data['assignment']['id'], near.pk)
        self.assertEqual(MeetupAssignment.objects.get(user=self.user).event_id, near.pk)

        response = self.post('go', scope='world', participate=True, visible_event_ids=[far.pk])
        self.assertEqual(response.data, {'status': 'no_match', 'assignment': None})
        self.assertEqual(MeetupAssignment.objects.get(user=self.user).event_id, near.pk)

        Profile.objects.filter(user=self.user).update(latitude=None, longitude=None)
        response = self.post('go', scope='world', participate=True, visible_event_ids=[near.pk])
        self.assertEqual(response.data, {'status': 'no_match', 'assignment': None})
        self.assertEqual(MeetupAssignment.objects.get(user=self.user).event_id, near.pk)

    @override_settings(TELEGRAM_BOT_USERNAME='meetup_test_bot', SEND_TO_TELEGRAM=True)
    def test_send_event_pin_to_requester(self):
        with patch('users.models.TelegramApiMixin._TelegramApiMixin__make_request') as send:
            send.return_value = True
            response = self.post('send_location', event_id=self.a.pk)
            self.assertEqual(response.status_code, 200, response.data)
            (url, payload), _ = send.call_args
            self.assertTrue(url.endswith('/sendLocation'))
            self.assertEqual(payload, {
                'chat_id': '1', 'latitude': self.a.latitude, 'longitude': self.a.longitude,
                'reply_markup': {'inline_keyboard': [[{
                    'text': self.a.address, 'url': f'https://t.me/meetup_test_bot?startapp=e_{self.a.public_id}',
                }]]},
            })
            send.reset_mock()
            hidden = self.post('send_location', event_id=self.a.pk, scope='custom', sources='', group_ids='')
            self.assertEqual(hidden.status_code, 404, hidden.data)
            send.assert_not_called()
            send.return_value = False
            failed = self.post('send_location', shared=True, public_id=self.a.public_id)
            self.assertEqual(failed.status_code, 502, failed.data)

    @override_settings(SEND_TO_TELEGRAM=True)
    def test_share_location_prepares_a_pin_for_the_active_telegram_user(self):
        with patch('users.models.TelegramApiMixin._TelegramApiMixin__urlopen') as api:
            response = api.return_value.__enter__.return_value
            response.read.return_value = b'{"ok":true,"result":{"id":"prepared-1"}}'
            result = self.post('share_location', event_id=self.a.pk, telegram_user_id=1)
            self.assertEqual(result.status_code, 200, result.data)
            self.assertEqual(result.data, {'prepared_message_id': 'prepared-1'})
            request, = api.call_args.args
            self.assertTrue(request.full_url.endswith('/savePreparedInlineMessage'))
            payload = json.loads(request.data)
            self.assertEqual(payload['user_id'], 1)
            self.assertEqual(payload['result'], {
                'type': 'location', 'id': self.a.public_id, 'title': self.a.title or self.a.address,
                'latitude': self.a.latitude, 'longitude': self.a.longitude,
            })
            self.assertTrue(all(payload[key] for key in (
                'allow_user_chats', 'allow_bot_chats', 'allow_group_chats', 'allow_channel_chats',
            )))
            self.assertNotIn('chat_id', payload)
            api.reset_mock()
            hidden = self.post('share_location', event_id=self.a.pk, telegram_user_id=1,
                               scope='custom', sources='', group_ids='')
            self.assertEqual(hidden.status_code, 404, hidden.data)
            other_user = self.post('share_location', shared=True, public_id=self.a.public_id, telegram_user_id=2)
            self.assertEqual(other_user.status_code, 502, other_user.data)
            api.assert_not_called()
            response.read.return_value = b'{"ok":false}'
            failed = self.post('share_location', shared=True, public_id=self.a.public_id, telegram_user_id=1)
            self.assertEqual(failed.status_code, 502, failed.data)
            api.assert_called_once()

    def test_group_picker_lists_only_own_groups_even_without_map_points(self):
        empty = TgGroup.objects.create(chat_id=-492, title='Empty', type='supergroup')
        channel = TgGroup.objects.create(chat_id=-493, title='Channel', type='channel')
        TgGroup.objects.create(chat_id=-494, title='Other group', type='group')
        Oauth.objects.get(user=self.user, provider=Oauth.PROVIDER_TELEGRAM).groups.add(empty, channel)

        response = self.client.get(URL, {'groups': '1'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data, {'groups': [
            {'chat_id': '-492', 'title': 'Empty'}, {'chat_id': '-491', 'title': 'Pilot'},
        ]})
        self.client.force_authenticate(user=None)
        self.assertIn(self.client.get(URL, {'groups': '1'}).status_code, (401, 403))

    def post(self, action, **data):
        return self.client.post(URL, {'action': action, 'chat_id': self.group.chat_id, **data}, format='json')

    def go(self, visible_event_ids=None):
        if visible_event_ids is None:
            visible_event_ids = list(MeetupEvent.objects.values_list('pk', flat=True))
        with patch('users.meetups.timezone.now', return_value=self.now):
            response = self.post('go', participate=True, visible_event_ids=visible_event_ids)
        self.assertEqual(response.status_code, 200, response.data)
        return response.data

    def test_suggest_visible_places_and_repeat_the_only_eligible_place(self):
        self.assertEqual(self.post('go', participate=True).status_code, 400)
        self.assertEqual(self.go([]), {'status': 'no_match', 'assignment': None})
        self.like(self.b)
        self.assertEqual(self.go([self.a.pk])['assignment']['id'], self.a.pk)

        self.now += timedelta(minutes=1)
        self.like(self.a)
        self.assertEqual(self.go([self.a.pk, self.b.pk])['assignment']['id'], self.b.pk)
        last_assignment = MeetupAssignment.objects.get(user=self.user)
        self.now += timedelta(minutes=1)
        self.post('place', event_id=self.a.pk, mark='excluded', value=True)
        self.assertEqual(self.go([self.a.pk, self.b.pk])['assignment']['id'], self.b.pk)
        last_assignment.refresh_from_db()
        self.assertLess(last_assignment.assigned_at, self.now)
        self.assertEqual(MeetupSuggestion.objects.filter(user=self.user).count(), 2)

    def test_move_between_publication_groups_releases_the_previous_place(self):
        self.assertEqual(self.go([self.a.pk])['assignment']['id'], self.a.pk)
        elsewhere = TgGroup.objects.create(chat_id=-493, title='Another group', type='group')
        Oauth.objects.get(user=self.user, provider=Oauth.PROVIDER_TELEGRAM).groups.add(elsewhere)
        outside = event_at(elsewhere, participant(elsewhere, 4), 'Outside')
        with (patch('users.meetups.notify_owners') as notify, patch('users.meetups.send_assignment'),
              self.captureOnCommitCallbacks(execute=True)):
            response = self.client.post(URL, {
                'action': 'go', 'chat_id': elsewhere.chat_id, 'participate': True,
                'visible_event_ids': [outside.pk],
            }, format='json')
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data['assignment']['id'], outside.pk)
        self.assertEqual(list(MeetupAssignment.objects.filter(user=self.user).values_list('event_id', flat=True)),
                         [outside.pk])
        notify.assert_called_once_with({self.a.pk, outside.pk})

    def test_older_assignment_in_a_visible_group_does_not_count_as_current(self):
        elsewhere = TgGroup.objects.create(chat_id=-493, title='Another group', type='group')
        outside = event_at(elsewhere, participant(elsewhere, 4), 'Outside')
        MeetupAssignment.objects.create(group=self.group, user=self.other, event=self.a,
                                        assigned_at=self.now - timedelta(minutes=10))
        MeetupAssignment.objects.create(group=elsewhere, user=self.other, event=outside,
                                        assigned_at=self.now - timedelta(minutes=5))
        MeetupPersonMark.objects.create(user=self.user, target=self.other, excluded=True)
        self.client.force_authenticate(self.host)
        owned = self.client.get(URL, {'action': 'mine'}).data['events']
        self.assertEqual([event['count'] for event in owned], [0])
        self.client.force_authenticate(self.user)
        self.assertEqual(self.go([self.a.pk])['assignment']['id'], self.a.pk)

    def test_shared_location_uses_public_id(self):
        self.assertRegex(self.a.public_id, r'^m[A-Za-z0-9_-]{8}$')
        self.assertNotEqual(self.a.public_id, self.b.public_id)
        response = self.client.get(URL, {'action': 'shared', 'event_id': self.a.public_id})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['event']['id'], self.a.pk)
        self.assertEqual(self.client.get(URL, {'action': 'shared', 'event_id': self.a.pk}).status_code, 404)

    def test_public_id_collision_gets_a_new_id(self):
        created = MeetupEvent.objects.create(
            owner=self.user, address='Collision', latitude=1, longitude=2, public_id=self.a.public_id,
        )
        self.assertRegex(created.public_id, r'^m[A-Za-z0-9_-]{8}$')
        self.assertNotEqual(created.public_id, self.a.public_id)

    def like(self, *events):
        for event in events:
            response = self.post('place', event_id=event.pk, mark='liked', value=True)
            self.assertEqual(response.status_code, 200, response.data)

    @override_settings(TELEGRAM_BOT_USERNAME='meetup_test_bot')
    def test_move_updates_counts_and_failed_retry_keeps_old_time(self):
        self.assertEqual(self.go([]), {'status': 'no_match', 'assignment': None})
        self.like(self.a)
        with (patch('users.meetups.TelegramApiMixin.send_to_telegram') as send,
              patch('users.meetups.TelegramApiMixin.send_location') as send_location):
            with self.captureOnCommitCallbacks(execute=True):
                result = self.go()
            self.assertEqual(result['assignment'], {
                'id': self.a.pk, 'public_id': self.a.public_id, 'address': 'A', 'latitude': 1, 'longitude': 2,
            })
            notified = {call.kwargs['user']: call.args[0] for call in send.call_args_list}
            self.assertIn('участников: 1.', notified[self.host])
            send_location.assert_called_once_with(self.user, self.a.latitude, self.a.longitude, reply_markup={
                'inline_keyboard': [[{'text': self.a.title or self.a.address,
                                      'url': f'https://t.me/meetup_test_bot?startapp=e_{self.a.public_id}'}]],
            })
            send.reset_mock()
            self.now += timedelta(hours=1)
            self.like(self.b)
            with self.captureOnCommitCallbacks(execute=True):
                self.assertEqual(self.go()['assignment']['id'], self.b.pk)
            notified = {call.kwargs['user']: call.args[0] for call in send.call_args_list}
            self.assertIn('участников: 0.', notified[self.host])
            self.assertIn('участников: 1.', notified[self.other])

        self.a.enabled = False
        self.a.save(update_fields=('enabled',))
        self.b.enabled = False
        self.b.save(update_fields=('enabled',))
        changed_at = self.now
        self.now += timedelta(hours=1)
        result = self.go()
        self.assertEqual(result['status'], 'no_match')
        self.assertIsNone(result['assignment'])
        self.assertEqual(MeetupAssignment.objects.get(user=self.user).assigned_at, changed_at)
        state = self.client.get(URL, {'chat_id': self.group.chat_id}).data
        self.assertEqual(state['events'], [])
        self.assertEqual(state['assignment']['id'], self.b.pk)

    def test_matching_mutual_freshness_blocking_and_exact_boundary(self):
        third = participant(self.group, 4)
        self.like(self.a, self.b)
        old_trace = MeetupAssignment.objects.create(group=self.group, user=self.other, event=self.a,
                                                    assigned_at=self.now - timedelta(hours=4))
        MeetupAssignment.objects.create(group=self.group, user=third, event=self.b,
                                        assigned_at=self.now - timedelta(minutes=5))
        MeetupPersonMark.objects.create(user=self.user, target=self.other, meet=True)
        MeetupPersonMark.objects.create(user=self.other, target=self.user, meet=True)
        self.assertEqual(self.go()['assignment']['id'], self.b.pk)
        MeetupAssignment.objects.filter(user=self.user).delete()
        MeetupSuggestion.objects.filter(user=self.user).delete()
        old_trace.assigned_at += timedelta(seconds=1)
        old_trace.save(update_fields=('assigned_at',))
        self.assertEqual(self.go()['assignment']['id'], self.a.pk)
        MeetupAssignment.objects.filter(user=self.user).delete()
        MeetupSuggestion.objects.filter(user=self.user).delete()
        MeetupPersonMark.objects.filter(user=self.other, target=self.user).update(excluded=True)
        self.assertEqual(self.go()['assignment']['id'], self.b.pk)
        MeetupAssignment.objects.filter(user=self.user).delete()
        MeetupSuggestion.objects.filter(user=self.user).delete()
        MeetupPersonMark.objects.filter(user=self.other, target=self.user).update(excluded=False)
        MeetupPersonMark.objects.filter(user=self.user, target=self.other).update(excluded=True)
        self.assertEqual(self.go()['assignment']['id'], self.b.pk)
        MeetupAssignment.objects.filter(user=self.user).delete()
        MeetupSuggestion.objects.filter(user=self.user).delete()
        self.client.force_authenticate(self.host)
        with patch('users.meetups.timezone.now', return_value=self.now):
            moved = self.post('move', event_id=self.a.pk, latitude=12, longitude=13)
        self.assertEqual(moved.status_code, 200, moved.data)
        self.client.force_authenticate(self.user)
        self.post('place', event_id=self.b.pk, mark='excluded', value=True)
        self.assertEqual(self.go()['assignment']['id'], self.a.pk)

    def test_go_prefers_outbound_trust_and_skips_mistrusted_hosts(self):
        self.like(self.a, self.b)
        MeetupAssignment.objects.create(group=self.group, user=self.other, event=self.b,
                                        assigned_at=self.now - timedelta(minutes=5))
        CurrentState.objects.create(user_from=self.host, user_to=self.user, attitude=CurrentState.TRUST)
        self.assertEqual(self.go()['assignment']['id'], self.b.pk)
        MeetupAssignment.objects.filter(user=self.user).delete()
        MeetupSuggestion.objects.filter(user=self.user).delete()

        trust = CurrentState.objects.create(user_from=self.user, user_to=self.host, attitude=CurrentState.TRUST)
        self.assertEqual(self.go()['assignment']['id'], self.a.pk)
        MeetupAssignment.objects.filter(user=self.user).delete()
        MeetupSuggestion.objects.filter(user=self.user).delete()

        trust.attitude = CurrentState.MISTRUST
        trust.save(update_fields=('attitude',))
        self.assertEqual(self.go()['assignment']['id'], self.b.pk)

    def test_mutual_wins_before_trace_age_and_equal_times_can_pick_either_place(self):
        self.like(self.a, self.b)
        MeetupAssignment.objects.create(group=self.group, user=self.other, event=self.a,
                                        assigned_at=self.now - timedelta(minutes=5))
        older = MeetupAssignment.objects.create(group=self.group, user=self.host, event=self.b,
                                                assigned_at=self.now - timedelta(minutes=10))
        MeetupPersonMark.objects.create(user=self.user, target=self.other, meet=True)
        MeetupPersonMark.objects.create(user=self.other, target=self.user, meet=True)
        MeetupPersonMark.objects.create(user=self.host, target=self.user, meet=True)
        self.assertEqual(self.go()['assignment']['id'], self.a.pk)
        MeetupAssignment.objects.filter(user=self.user).delete()
        MeetupSuggestion.objects.filter(user=self.user).delete()
        older.assigned_at += timedelta(minutes=5)
        older.save(update_fields=('assigned_at',))
        MeetupPersonMark.objects.create(user=self.user, target=self.host, meet=True)
        with patch('users.meetups.random.choice', return_value=self.b.pk) as choose:
            self.assertEqual(self.go()['assignment']['id'], self.b.pk)
        self.assertEqual(set(choose.call_args.args[0]), {self.a.pk, self.b.pk})

    def test_either_one_way_mark_beats_an_older_neutral_trace(self):
        self.like(self.a, self.b)
        MeetupAssignment.objects.create(group=self.group, user=self.other, event=self.a,
                                        assigned_at=self.now - timedelta(minutes=5))
        MeetupAssignment.objects.create(group=self.group, user=self.host, event=self.b,
                                        assigned_at=self.now - timedelta(minutes=10))
        MeetupPersonMark.objects.create(user=self.user, target=self.other, meet=True)
        self.assertEqual(self.go()['assignment']['id'], self.a.pk)
        MeetupAssignment.objects.filter(user=self.user).delete()
        MeetupSuggestion.objects.filter(user=self.user).delete()
        MeetupPersonMark.objects.filter(user=self.user, target=self.other).delete()
        MeetupPersonMark.objects.create(user=self.other, target=self.user, meet=True)
        self.assertEqual(self.go()['assignment']['id'], self.a.pk)

    def test_absent_or_false_participation_never_writes_or_replaces_a_trace(self):
        self.like(self.a, self.b)
        for data in ({}, {'participate': False}, {'participate': 'true'}, {'participate': 1}):
            self.assertEqual(self.post('go', **data).status_code, 400)
        self.assertFalse(MeetupAssignment.objects.filter(user=self.user).exists())
        self.go()
        current = MeetupAssignment.objects.get(user=self.user)
        self.assertEqual(self.post('go').status_code, 400)
        stored = MeetupAssignment.objects.get(user=self.user)
        self.assertEqual((stored.event_id, stored.assigned_at), (current.event_id, current.assigned_at))

    def test_only_eligible_places_from_visible_hosts_are_candidates(self):
        elsewhere = TgGroup.objects.create(chat_id=-493, title='Another group', type='group')
        outside = event_at(elsewhere, participant(elsewhere, 4), 'Outside')
        disabled = event_at(self.group, self.host, 'Disabled')
        disabled.enabled = False
        disabled.save(update_fields=('enabled',))
        self.like(self.a)
        MeetupPlaceMark.objects.create(user=self.user, event=outside, liked=True)
        self.assertEqual(self.post('place', event_id=self.a.pk, mark='excluded', value=True).data,
                         {'liked': True, 'excluded': True})
        visible_event_ids = [self.a.pk, outside.pk, disabled.pk]
        self.assertEqual(self.go(visible_event_ids), {'status': 'no_match', 'assignment': None})
        self.assertEqual(self.go([*visible_event_ids, self.b.pk])['assignment']['id'], self.b.pk)

    def test_map_scope_uses_organizer_visibility_across_publication_groups(self):
        elsewhere = TgGroup.objects.create(chat_id=-492, title='Another group', type='group')
        Oauth.objects.get(user=self.host).groups.add(elsewhere)
        outside = event_at(elsewhere, self.host, 'Outside')
        visitor = participant(elsewhere, 4)
        personal_only = event_at(elsewhere, visitor, 'Personal')
        CurrentState.objects.create(user_from=self.host, user_to=self.user, attitude=CurrentState.TRUST)
        CurrentState.objects.create(user_from=self.user, user_to=visitor, attitude=CurrentState.TRUST)
        personal = {'scope': 'personal', 'filters': '1'}
        combined = {'scope': 'custom', 'sources': 'personal', 'filters': '1', 'group_ids': str(self.group.chat_id)}
        group = {'chat_id': self.group.chat_id}
        own = event_at(self.group, self.user, 'Own')
        self.assertIn(own.pk, {row['id'] for row in self.client.get(URL, {'action': 'mine'}).data['events']})

        def ids(params):
            response = self.client.get(URL, params)
            self.assertEqual(response.status_code, 200, response.data)
            return {event['id'] for event in response.data['events']}

        personal_events = {self.a.pk, outside.pk, personal_only.pk, own.pk}
        self.assertEqual(ids(personal), personal_events)
        self.assertEqual(ids(dict(personal, scope='custom', sources='personal')), personal_events)
        self.assertEqual(ids(group), {self.a.pk, self.b.pk, outside.pk, own.pk})
        self.assertEqual(ids(combined), {self.a.pk, self.b.pk, outside.pk, personal_only.pk, own.pk})
        self.assertEqual(ids({'scope': 'all', 'filters': '1'}), {self.a.pk, self.b.pk, outside.pk, personal_only.pk, own.pk})
        self.assertEqual(ids(dict(combined, sources='all,personal')), set())
        global_scope = {'scope': 'all'}
        self.assertEqual(self.post('place', **global_scope, event_id=outside.pk, mark='liked', value=True).status_code, 200)
        self.assertEqual(self.post('go', **global_scope, participate=True, visible_event_ids=[outside.pk]).data['assignment']['id'], outside.pk)
        self.assertEqual(self.post('place', **personal, event_id=self.b.pk, mark='liked', value=True).status_code, 404)
        self.assertEqual(self.post('place', **personal, event_id=outside.pk, mark='liked', value=True).status_code, 200)
        self.assertEqual(self.post('go', **personal, participate=True, visible_event_ids=[outside.pk]).data['assignment']['id'], outside.pk)
        reminder = self.client.post(URL, {'action': 'assignment'}, format='json')
        self.assertEqual(reminder.status_code, 200)
        self.assertEqual(reminder.data['assignment']['id'], outside.pk)

        CurrentState.objects.create(user_from=self.user, user_to=self.host, attitude=CurrentState.MISTRUST)
        self.assertEqual(ids(personal), {personal_only.pk, own.pk})
        self.assertEqual(ids(group), {self.b.pk, own.pk})
        self.assertEqual(ids(global_scope), {self.b.pk, personal_only.pk, own.pk})
        self.assertEqual(self.client.get(URL, {'action': 'shared', 'event_id': outside.pk}).status_code, 404)
        self.assertIsNone(self.client.get(URL, personal).data['assignment'])
        self.assertIsNone(self.client.post(URL, {'action': 'assignment'}, format='json').data['assignment'])
        self.assertEqual(self.post('go', **personal, participate=True, visible_event_ids=[outside.pk]).data,
                         {'status': 'no_match', 'assignment': None})
        self.assertEqual(self.post('place', **personal, event_id=outside.pk, mark='liked', value=False).status_code, 404)
        self.assertEqual(self.post('place', event_id=outside.pk, mark='liked', value=False).status_code, 404)
        self.assertTrue(MeetupAssignment.objects.filter(user=self.user, event=outside).exists())
        self.client.force_authenticate(self.host)
        self.assertIsNone(self.client.post(URL, {'action': 'assignment'}, format='json').data['assignment'])
        self.assertEqual(self.client.get(URL, {'target_uuid': self.user.profile.uuid}).status_code, 404)
        self.assertEqual(self.client.get(URL, {'chat_id': elsewhere.chat_id, 'action': 'mine'}).data['events'][0]['count'], 0)

    def test_marks_and_organizer_data_are_private(self):
        target = {'target_uuid': str(self.other.profile.uuid)}
        self.assertEqual(self.post('person', **target, mark='meet', value=True).data,
                         {'meet': True, 'excluded': False})
        self.assertEqual(self.client.get(URL, target).data, {'meet': True, 'excluded': False})
        self.assertEqual(self.post('toggle', event_id=self.a.pk, value=False).status_code, 404)
        self.assertEqual(self.post('mine').data, {'events': []})
        self.client.force_authenticate(self.other)
        self.assertEqual(self.client.get(URL, {'target_uuid': self.user.profile.uuid}).data,
                         {'meet': False, 'excluded': False})
        self.assertEqual([item['id'] for item in self.post('mine').data['events']], [self.b.pk])
        self.assertIsNone(self.client.get(URL, {'chat_id': self.group.chat_id}).data['assignment'])

    def test_map_publication_and_owner_management(self):
        scope = {'scope': 'custom', 'group_ids': str(self.group.chat_id)}
        create = dict(scope, action='create', latitude=55.75, longitude=37.62)
        self.assertEqual(self.client.post(URL, create, format='json').status_code, 400)
        create['title'] = 'Evening venue'
        response = self.client.post(URL, create, format='json')
        self.assertEqual(response.status_code, 201, response.data)
        event = response.data['event']
        self.assertEqual(event['status'], 'enabled')
        self.assertEqual(event['title'], 'Evening venue')
        self.assertTrue(event['photo_url'])
        self.assertEqual(self.client.post(URL, create, format='json').data['event']['id'], event['id'])
        self.assertEqual(self.client.post(URL, dict(create, latitude=91), format='json').status_code, 400)

        event_id = event['id']
        public_id = event['public_id']
        profile = self.user.profile
        profile.latitude = profile.longitude = None
        profile.save(update_fields=['latitude', 'longitude'])
        second = self.client.post(URL, dict(create, title='Second venue'), format='json')
        self.assertEqual(second.status_code, 201, second.data)
        own_ids = {event_id, second.data['event']['id']}
        for params in (scope, {'action': 'mine'}, scope):
            rows = self.client.get(URL, params).data['events']
            expected = own_ids if params.get('action') == 'mine' else own_ids | {self.a.pk, self.b.pk}
            self.assertEqual({row['id'] for row in rows}, expected)
            self.assertTrue(all(row['enabled'] for row in rows))
        self.assertFalse(self.client.get(URL, {'scope': 'custom'}).data['events'])
        self.assertFalse(MeetupEvent.objects.get(pk=event_id).approved)
        self.assertEqual(self.post('place', **scope, event_id=event_id, mark='liked', value=True).data,
                         {'liked': True, 'excluded': False})
        self.assertEqual(self.post('place', mine=True, event_id=event_id, mark='excluded', value=True).data,
                         {'liked': True, 'excluded': True})
        mine = {row['id']: row for row in self.client.get(URL, {'action': 'mine'}).data['events']}[event_id]
        self.assertTrue(mine['liked'])
        self.assertTrue(mine['excluded'])
        self.assertEqual(self.post('place', mine=True, event_id=event_id, mark='excluded', value=False).data,
                         {'liked': True, 'excluded': False})

        self.client.force_authenticate(self.other)
        shared = {'action': 'shared', 'event_id': public_id}
        self.assertEqual(self.client.get(URL, dict(shared, event_id='-1')).status_code, 404)
        self.assertEqual(self.post('place', mine=True, event_id=event_id, mark='liked', value=True).status_code, 404)
        self.assertIn(event_id, [row['id'] for row in self.client.get(URL, scope).data['events']])
        active = self.client.get(URL, shared).data['event']
        self.assertEqual(active['id'], event_id)
        self.assertFalse(active['read_only'])
        self.assertEqual(self.post('place', shared=True, public_id=public_id, mark='excluded', value=True).data,
                         {'liked': False, 'excluded': True})
        self.assertTrue(self.client.get(URL, shared).data['event']['excluded'])
        self.assertEqual(self.post('place', shared=True, public_id=public_id, mark='excluded', value=False).data,
                         {'liked': False, 'excluded': False})
        self.assertEqual(self.post('place', **scope, event_id=event_id, mark='liked', value=True).data,
                         {'liked': True, 'excluded': False})
        self.assertEqual(self.post('archive', event_id=event_id).status_code, 404)
        self.assertEqual(self.post('move', event_id=event_id, latitude=1, longitude=2).status_code, 404)
        self.assertEqual(self.post('go', **scope, participate=True, visible_event_ids=[event_id]).data['assignment']['id'], event_id)
        other_profile = self.other.profile
        other_coordinates = other_profile.latitude, other_profile.longitude
        other_profile.latitude = other_profile.longitude = None
        other_profile.save(update_fields=['latitude', 'longitude'])
        self.assertEqual(self.client.get(URL, shared).data['event']['id'], event_id)
        self.assertEqual(self.post('place', shared=True, public_id=public_id, mark='liked', value=True).status_code, 200)
        Oauth.objects.get(user=self.other, provider=Oauth.PROVIDER_TELEGRAM).groups.clear()
        self.assertEqual(self.client.get(URL, shared).data['event']['id'], event_id)
        self.assertEqual(self.client.get(URL, dict(shared, share_token='0' * 64)).data,
                         self.client.get(URL, shared).data)
        self.assertEqual(self.post('place', shared=True, public_id=public_id, mark='liked', value=True).status_code, 200)
        other_profile.latitude, other_profile.longitude = other_coordinates
        other_profile.save(update_fields=['latitude', 'longitude'])
        self.assertEqual(self.client.get(URL, scope).status_code, 403)

        self.client.force_authenticate(self.user)
        self.assertIn(event_id, [row['id'] for row in self.client.get(URL, scope).data['events']])
        self.assertEqual(self.post('place', **scope, event_id=event_id, mark='liked', value=True).data,
                         {'liked': True, 'excluded': False})
        self.assertEqual(self.post('place', **scope, event_id=event_id, mark='excluded', value=True).data,
                         {'liked': True, 'excluded': True})
        self.assertEqual(self.post('place', **scope, event_id=event_id, mark='excluded', value=False).data,
                         {'liked': True, 'excluded': False})
        moved = self.post('move', event_id=event_id, latitude=1, longitude=2)
        self.assertEqual(moved.status_code, 200, moved.data)
        movement_time = MeetupEvent.objects.get(pk=event_id).moved_at
        self.assertIsNotNone(movement_time)
        self.assertEqual(self.post('move', event_id=event_id, latitude=1, longitude=2).status_code, 200)
        self.assertEqual(MeetupEvent.objects.get(pk=event_id).moved_at, movement_time)
        self.assertEqual(self.post('toggle', event_id=event_id, value=False).status_code, 200)
        self.assertNotIn(event_id, [row['id'] for row in self.client.get(URL, scope).data['events']])
        self.assertEqual(self.post('place', mine=True, event_id=event_id, mark='liked', value=True).status_code, 404)
        Oauth.objects.get(user=self.other, provider=Oauth.PROVIDER_TELEGRAM).groups.add(self.group)
        self.client.force_authenticate(self.other)
        disabled = self.client.get(URL, shared).data['event']
        self.assertEqual(set(disabled), {
            'id', 'public_id', 'address', 'latitude', 'longitude', 'title', 'status', 'enabled', 'read_only',
        })
        self.assertEqual(disabled['id'], event_id)
        self.assertFalse(disabled['enabled'])
        self.assertTrue(disabled['read_only'])
        after_disable = self.post('go', **scope, participate=True, visible_event_ids=[event_id])
        self.assertEqual(after_disable.data['status'], 'no_match')
        self.assertIsNone(after_disable.data['assignment'])
        self.assertEqual(self.post('place', shared=True, public_id=public_id, mark='liked', value=True).status_code, 404)
        self.client.force_authenticate(self.user)
        self.assertEqual(self.post('toggle', event_id=event_id, value=True).status_code, 200)
        self.assertEqual(self.client.get(URL, shared).data['event']['id'], event_id)
        self.assertFalse(self.client.get(URL, shared).data['event']['read_only'])
        self.assertEqual(self.post('archive', event_id=event_id).status_code, 200)
        self.assertEqual(self.client.get(URL, shared).status_code, 404)
        self.assertEqual(self.post('toggle', event_id=event_id, value=True).status_code, 404)
        saved = self.client.get(URL, {'action': 'mine'}).data['events'][0]
        self.assertEqual((saved['status'], saved['latitude'], saved['longitude']), ('archived', 1, 2))

    @override_settings(TELEGRAM_BOT_TOKEN='123:private')
    @patch('users.views.urllib.request.build_opener')
    def test_bot_submission_and_toggle(self, build_opener):
        self.client.force_authenticate(None)
        actor = {'tg_token': '123:private', 'user_uuid': str(self.user.profile.uuid)}
        membership = Oauth.objects.get(user=self.user, provider=Oauth.PROVIDER_TELEGRAM)
        membership.groups.clear()
        submitted = self.client.post(URL, {
            **actor, 'action': 'submit', 'address': 'Venue', 'latitude': 1, 'longitude': 2,
        }, format='json')
        self.assertEqual(submitted.status_code, 201, submitted.data)
        self.assertIsNone(submitted.data['review_chat_id'])
        event_id = submitted.data['id']
        self.assertEqual(submitted.data['public_id'], MeetupEvent.objects.get(pk=event_id).public_id)
        published = MeetupEvent.objects.get(pk=event_id)
        self.assertIsNone(published.group_id)
        self.assertTrue(published.enabled)
        mine = self.client.post(URL, {**actor, 'action': 'mine'}, format='json')
        self.assertEqual(mine.status_code, 200, mine.data)
        self.assertEqual([event['id'] for event in mine.data['events']], [event_id])
        membership.groups.add(self.group)
        self.assertEqual(self.client.get(URL, {'chat_id': self.group.chat_id, **actor}).status_code, 401)
        self.assertEqual(self.post('mine', user_uuid=actor['user_uuid']).status_code, 401)
        toggled = self.client.post(URL, {**actor, 'action': 'toggle', 'event_id': event_id, 'value': False},
                                   format='json')
        self.assertEqual(toggled.status_code, 200, toggled.data)
        self.assertEqual(self.post('person_state', **actor, target_uuid=str(self.other.profile.uuid)).data,
                         {'meet': False, 'excluded': False})


class ConcurrentMeetupTests(TransactionTestCase):
    @skipUnlessDBFeature('has_select_for_update_of')
    @patch('users.meetups.TelegramApiMixin.send_to_telegram')
    def test_parallel_retries_leave_one_current_assignment(self, send):
        group = TgGroup.objects.create(chat_id=-492, title='Pilot', type='group')
        actor = participant(group, 1)
        places = [event_at(group, actor, address) for address in ('A', 'B')]
        for place in places:
            MeetupPlaceMark.objects.create(user=actor, event=place, liked=True)
        ready = Barrier(2, timeout=10)

        def go():
            close_old_connections()
            try:
                client = APIClient()
                client.force_authenticate(actor)
                ready.wait()
                response = client.post(URL, {'action': 'go', 'chat_id': group.chat_id,
                                             'participate': True, 'visible_event_ids': [place.pk for place in places]}, format='json')
                return response.status_code, response.data
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: go(), range(2)))
        self.assertEqual([status for status, _ in results], [200, 200], results)
        self.assertEqual({result['assignment']['id'] for _, result in results}, {place.pk for place in places})
        self.assertEqual(MeetupAssignment.objects.filter(group=group, user=actor).count(), 1)
        client = APIClient()
        client.force_authenticate(actor)
        counts = client.get(URL, {'chat_id': group.chat_id, 'action': 'mine'}).data['events']
        self.assertEqual(sorted(event['count'] for event in counts), [0, 1])
