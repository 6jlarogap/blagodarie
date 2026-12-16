from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from .dating import advance_deadlines
from .models import DatingInvitationAcceptance, MeetupEvent, MeetupPersonMark, Oauth, Profile


@override_settings(TELEGRAM_BOT_USERNAME='dating_test_bot', SEND_TO_TELEGRAM=False, TIME_ZONE='UTC', USE_TZ=False)
class DatingAPITests(TestCase):
    @override_settings(TELEGRAM_BOT_TOKEN='dating-test-token')
    def test_bot_invite_requires_trusted_sender_and_reuses_current_lobby_invite(self):
        uid = 123456789
        Oauth.objects.create(user=self.first, provider=Oauth.PROVIDER_TELEGRAM, uid=str(uid))
        bot_url = self.base + 'invite/bot/'
        credentials = {'tg_token': 'dating-test-token', 'tg_uid': uid}

        self.assertEqual(self.client.post(bot_url, {'tg_uid': uid}, format='json').status_code, 403)
        self.assertEqual(self.client.post(
            bot_url, {**credentials, 'tg_token': 'wrong'}, format='json',
        ).status_code, 403)
        self.assertEqual(self.client.post(
            bot_url, {**credentials, 'tg_uid': uid + 1}, format='json',
        ).status_code, 403)

        with override_settings(TELEGRAM_BOT_USERNAME=None), patch(
            'users.models.TelegramApiMixin.get_bot_data',
            return_value={'username': 'dating_test_bot'},
        ):
            self.client.force_authenticate(self.first)
            miniapp = self.client.post(self.base + 'invite/', {'current_lobby': True}, format='json')
            self.assertEqual(miniapp.status_code, 200)
            self.client.force_authenticate(None)
            bot = self.client.post(bot_url, credentials, format='json')
            self.assertEqual(bot.status_code, 200)
            self.assertEqual(bot.data['url'], miniapp.data['url'])
            self.assertEqual(bot.data['start_param'], miniapp.data['start_param'])

    base = '/api/group/evening/dating/'
    start = datetime(2026, 12, 12, 18, tzinfo=timezone.utc)
    end = start + timedelta(hours=2)

    def setUp(self):
        self.owner = self.make_user('owner')
        self.other_owner = self.make_user('other_owner')
        self.first = self.make_user('first')
        self.second = self.make_user('second')
        self.first_event = self.make_event(self.owner, 'First restaurant')
        self.second_event = self.make_event(self.other_owner, 'Second restaurant')
        self.clock = patch('users.dating.timezone.now', return_value=self.start.replace(tzinfo=None))
        self.now = self.clock.start()
        self.addCleanup(self.clock.stop)
        self.client = APIClient()

    def make_user(self, username):
        user = get_user_model().objects.create_user(username=username)
        Profile.objects.get_or_create(user=user)
        return user

    def make_event(self, owner, title):
        return MeetupEvent.objects.create(
            owner=owner, title=title, address='Restaurant address', enabled=True,
            latitude=52.52, longitude=13.40,
        )

    def as_user(self, user):
        self.client.force_authenticate(user)

    def event_url(self, event):
        return self.base + f'events/{event.public_id}/'

    def action(self, event, action, **data):
        result = self.client.post(self.event_url(event), {'action': action, **data}, format='json')
        self.assertEqual(result.status_code, 200, result.data)
        return result.data

    def configure(self, event, user):
        self.as_user(user)
        self.action(event, 'configure', starts_at=self.start.isoformat(), ends_at=self.end.isoformat(),
                    enabled=True, price='20', entry_terms='Entrance', landmark='Near park')

    def setup_participant(self, user, gender, seeking):
        self.as_user(user)
        response = self.client.patch(self.base + 'settings/', {
            'age': 26, 'pseudonym': user.username, 'gender': gender, 'looking_for': [seeking],
            'adult_confirmed': True, 'expanded': True, 'show_portrait': False,
            'departure_latitude': 52.52, 'departure_longitude': 13.40, 'radius_km': 2,
            'availability': [{'start': self.start.isoformat(), 'end': self.end.isoformat()}],
        }, format='json')
        self.assertEqual(response.status_code, 200, response.data)
        self.assertTrue(response.data['complete'])

    def join(self, user, event):
        self.as_user(user)
        before = self.client.get(self.event_url(event)).data
        return self.action(event, 'join', round_closes_at=before['event']['closes_at'])

    def test_ninth_participant_can_join(self):
        self.configure(self.first_event, self.owner)
        for index in range(9):
            user = self.make_user(f'participant{index}')
            self.setup_participant(user, 'female', 'male')
            self.join(user, self.first_event)

    def start_pair(self):
        self.configure(self.first_event, self.owner)
        self.configure(self.second_event, self.other_owner)
        self.setup_participant(self.first, 'female', 'male')
        self.setup_participant(self.second, 'male', 'female')
        self.join(self.first, self.first_event)
        lobby = self.join(self.second, self.second_event)
        candidate = lobby['people'][0]
        self.assertEqual(candidate['pseudonym'], self.first.username)
        self.assertNotEqual(candidate['id'], str(self.first.profile.uuid))
        self.assertNotIn('departure_latitude', candidate)
        self.now.return_value += timedelta(minutes=5)
        advance_deadlines()
        paired = self.client.get(self.event_url(self.second_event)).data['pair']
        self.assertEqual(paired['stage'], 'offered')
        self.assertIsNone(paired['partner'])
        pair_id = paired['id']
        self.action(self.second_event, 'accept_pair', pair_id=pair_id)
        self.as_user(self.first)
        self.action(self.first_event, 'accept_pair', pair_id=pair_id)

        venue_id = self.second_event.public_id
        self.action(self.first_event, 'vote', pair_id=pair_id, venue_id=venue_id)
        self.as_user(self.second)
        time_choice = self.action(self.second_event, 'vote', pair_id=pair_id, venue_id=venue_id)
        self.assertEqual(time_choice['pair']['stage'], 'choosing_time')
        slot = time_choice['time_options'][0]
        self.action(self.second_event, 'vote', pair_id=pair_id, venue_id=venue_id, time=slot)
        self.as_user(self.first)
        pending = self.action(self.first_event, 'vote', pair_id=pair_id, venue_id=venue_id, time=slot)
        self.assertEqual(pending['pair']['stage'], 'awaiting_owner')
        self.assertEqual(pending['pair']['venue']['title'], self.second_event.title)
        return pair_id

    def test_invite_reuses_link_and_revocation_invalidates_preview(self):
        from .models import DatingInvitationView

        self.assertIn(self.client.post(self.base + 'invite/').status_code, (401, 403))
        self.as_user(self.first)
        invitation = self.client.post(self.base + 'invite/').data
        self.assertTrue(invitation['qr'].startswith('data:image/svg+xml;base64,'))
        self.assertIn('?start=' + invitation['start_param'], invitation['url'])
        self.assertEqual(self.client.post(self.base + 'invite/').data['url'], invitation['url'])
        preview = self.base + f'invite/{invitation["start_param"]}/'
        self.assertEqual(self.client.get(preview).status_code, 404)
        self.assertFalse(DatingInvitationView.objects.exists())
        self.as_user(self.second)
        self.assertFalse(self.client.get(preview).data['accepted'])
        first_view = DatingInvitationView.objects.get()
        self.assertFalse(self.client.get(preview).data['accepted'])
        self.assertTrue(self.client.post(preview).data['accepted'])
        self.assertTrue(self.client.post(preview).data['accepted'])
        self.as_user(self.first)
        self.assertEqual(self.client.delete(self.base + 'invite/').status_code, 204)
        self.as_user(self.second)
        self.assertEqual(self.client.get(preview).status_code, 404)
        self.assertEqual(self.client.post(preview).status_code, 404)
        self.assertEqual(DatingInvitationView.objects.get().viewed_at, first_view.viewed_at)

    def test_expired_and_excluded_invitations_are_unavailable(self):
        self.as_user(self.first)
        date = self.start.date() + timedelta(days=1)
        invitation = self.client.post(self.base + 'invite/', {'date': str(date)}, format='json').data
        self.assertEqual(self.client.post(self.base + 'invite/').data['url'], invitation['url'])
        preview = self.base + f'invite/{invitation["start_param"]}/'
        self.as_user(self.second)
        self.assertEqual(self.client.get(preview).status_code, 200)
        mark = MeetupPersonMark.objects.create(user=self.second, target=self.first, excluded=True)
        self.assertEqual(self.client.get(preview).status_code, 404)
        mark.delete()
        self.now.return_value += timedelta(days=2)
        self.assertEqual(self.client.get(preview).status_code, 404)

    def test_selecting_another_date_preserves_previous_link(self):
        self.as_user(self.first)
        current = self.client.post(self.base + 'invite/').data
        date = self.start.date() + timedelta(days=1)
        future = self.client.post(self.base + 'invite/', {'date': str(date)}, format='json').data
        self.assertNotEqual(current['url'], future['url'])
        self.assertEqual(self.client.post(self.base + 'invite/').data['url'], future['url'])
        current_url = self.base + f'invite/{current["start_param"]}/'
        future_url = self.base + f'invite/{future["start_param"]}/'
        self.as_user(self.second)
        self.assertEqual(self.client.get(current_url).status_code, 200)
        self.assertEqual(self.client.get(future_url).status_code, 200)
        self.as_user(self.first)
        self.assertEqual(self.client.delete(self.base + f'invite/?date={date}').status_code, 204)
        self.as_user(self.second)
        self.assertEqual(self.client.get(future_url).status_code, 404)
        self.assertEqual(self.client.get(current_url).status_code, 200)

    def test_first_active_invitation_receives_attribution_once(self):
        self.configure(self.first_event, self.owner)
        self.as_user(self.owner)
        first = self.client.post(self.base + 'invite/').data
        self.as_user(self.other_owner)
        second = self.client.post(self.base + 'invite/').data
        self.setup_participant(self.first, 'female', 'male')
        accepted = self.client.post(self.base + f'invite/{first["start_param"]}/')
        self.assertTrue(accepted.data['accepted'])
        self.assertEqual(accepted.data['event_id'], self.first_event.public_id)
        self.assertEqual(self.client.post(self.base + f'invite/{second["start_param"]}/').status_code, 400)
        self.assertIsNone(DatingInvitationAcceptance.objects.get(recipient=self.first.profile).joined_at)
        self.join(self.first, self.first_event)
        attribution = DatingInvitationAcceptance.objects.get(recipient=self.first.profile)
        self.assertEqual(attribution.inviter, self.owner.profile)
        self.assertIsNotNone(attribution.joined_at)

    def test_cross_venue_lobby_owner_confirmation_and_cancellation(self):
        pair_id = self.start_pair()
        self.as_user(self.owner)
        wrong_owner = self.client.post(self.event_url(self.first_event), {
            'action': 'owner_confirm', 'pair_id': pair_id,
        }, format='json')
        self.assertEqual(wrong_owner.status_code, 400)
        self.as_user(self.other_owner)
        confirmed = self.action(self.second_event, 'owner_confirm', pair_id=pair_id)
        self.assertEqual(confirmed['owner_requests'][0]['stage'], 'confirmed')
        self.assertIsNone(confirmed['owner_requests'][0]['partner'])
        self.as_user(self.first)
        code = self.client.get(self.event_url(self.first_event)).data['pair']['code']
        self.assertEqual(len(code), 6)
        cancelled = self.action(self.first_event, 'cancel', pair_id=pair_id)
        self.assertEqual(cancelled['pair']['stage'], 'cancelled')
        self.assertIsNone(cancelled['pair']['code'])

    def test_owner_timeout_pauses_selected_venue(self):
        self.start_pair()
        self.now.return_value += timedelta(minutes=1)
        advance_deadlines()
        self.as_user(self.second)
        snapshot = self.client.get(self.event_url(self.second_event)).data
        self.assertEqual(snapshot['pair']['stage'], 'cancelled')
        self.assertFalse(snapshot['event']['enabled'])

    def test_watch_runs_once_then_at_five_second_intervals(self):
        command = 'users.management.commands.advance_dating_deadlines'
        with patch(command + '.advance_deadlines') as advance, patch(
            command + '.sleep', side_effect=[None, KeyboardInterrupt],
        ) as sleep:
            call_command('advance_dating_deadlines', '--watch')
        self.assertEqual(advance.call_count, 2)
        self.assertEqual([call.args for call in sleep.call_args_list], [(5,), (5,)])
