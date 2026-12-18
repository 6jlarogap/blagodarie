from datetime import datetime, timedelta, timezone
from unittest import TestCase
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase as DjangoTestCase
from django.test import override_settings
from rest_framework.test import APIClient

from . import dating_game as game
from .dating_round import DatingActionError
from .models import DatingInvitationAcceptance, Oauth, Profile


class DatingGameTest(TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 13, 18, tzinfo=timezone.utc)
        self.state = {}
        self.advance()
        self.point = {'latitude': 52.52, 'longitude': 13.405}

    def allowed(self, first, second):
        return all(
            target not in self.state.get('blocks', {}).get(actor, [])
            for actor, target in ((first, second), (second, first))
        )

    def advance(self):
        game.advance(self.state, self.now, self.allowed)

    def view(self, actor):
        return game.view(self.state, actor, self.now, self.allowed)

    def move(self, actor, **position):
        self.act(actor, 'movement_started')
        self.act(actor, 'position', **position)

    def act(self, actor, action, **data):
        pair = self.view(actor)['pair']
        game.act(
            self.state, actor, {
                'action': action, 'round_closes_at': self.state['round_closes_at'],
                'pair_id': pair['id'] if pair else None, **data,
            }, self.now, self.allowed,
            {'age': 28, 'gender': 'female' if actor == '1' else 'male', 'pseudonym': actor},
        )

    def test_opens_are_directed_and_survive_rejoining_and_rounds(self):
        for actor in ('1', '2'):
            self.act(actor, 'join', **self.point)
        target = self.view('1')['participants'][0]['person_id']
        self.act('1', 'like', person_id=target)
        self.assertFalse(self.view('1')['participants'][0]['opened'])
        self.act('1', 'open', person_id=target)
        self.act('1', 'open', person_id=target)
        self.assertEqual(self.state['people']['1']['opened'], ['2'])
        self.assertFalse(self.view('2')['participants'][0]['opened'])
        self.act('1', 'leave')
        self.act('1', 'join', **self.point)
        self.assertTrue(self.view('1')['participants'][0]['opened'])
        for elapsed in (timedelta(minutes=5), timedelta(days=1)):
            self.now += elapsed
            self.advance()
            for actor in ('1', '2'):
                self.act(actor, 'join', **self.point)
            self.assertTrue(self.view('1')['participants'][0]['opened'])
            self.assertFalse(self.view('2')['participants'][0]['opened'])

    def test_likes_survive_leaving_and_rounds_and_require_mutuality(self):
        for actor in ('1', '2'):
            self.act(actor, 'join', **self.point)
        self.act('1', 'like', person_id=self.view('1')['participants'][0]['person_id'])
        self.act('2', 'leave')
        self.act('2', 'join', **self.point)
        self.assertTrue(self.view('1')['participants'][0]['liked'])
        self.state['people']['2']['expanded'] = True
        self.now += timedelta(minutes=5)
        self.advance()
        self.assertIsNone(self.view('1')['pair'])
        for actor in ('1', '2'):
            self.act(actor, 'join', **self.point)
        self.assertTrue(self.view('1')['participants'][0]['liked'])
        self.act('2', 'like', person_id=self.view('2')['participants'][0]['person_id'])
        self.act('1', 'leave')
        self.act('1', 'join', **self.point)
        self.assertTrue(self.view('1')['participants'][0]['liked'])
        self.assertTrue(self.view('2')['participants'][0]['liked'])
        self.now += timedelta(minutes=5)
        self.advance()
        self.assertIsNotNone(self.view('1')['pair'])
        self.assertEqual(self.state['people']['1']['liked'], ['2'])
        self.assertEqual(self.state['people']['2']['liked'], ['1'])

    def test_ninth_participant_can_join(self):
        for actor in map(str, range(1, 10)):
            self.act(actor, 'join', **self.point)

        self.assertTrue(self.view('9')['joined'])

    def draw(self):
        for actor in ('1', '2'):
            self.act(actor, 'join', **self.point)
        for actor in ('1', '2'):
            self.act(actor, 'like', person_id=self.view(actor)['participants'][0]['person_id'])
        self.now += timedelta(minutes=5)
        self.advance()

    def test_round_clears_and_overlap_requires_both_manual_stops(self):
        self.draw()
        self.assertFalse(self.view('1')['joined'])
        self.assertEqual(self.view('1')['participants'], [])
        with self.assertRaises(DatingActionError):
            self.act('1', 'position', **self.point)
        self.move('1', **self.point)
        self.assertIsNone(self.view('2')['pair']['overlap_started_at'])
        self.move('2', latitude=52.5201, longitude=13.405)
        self.now += timedelta(seconds=2)
        self.advance()
        self.assertIsNone(self.view('2')['pair']['place'])
        self.act('2', 'movement_started')
        self.now += timedelta(seconds=3)
        self.advance()
        self.assertIsNone(self.view('1')['pair']['place'])
        self.act('2', 'position', latitude=52.5202, longitude=13.405)
        self.now += timedelta(seconds=4)
        self.advance()
        self.assertIsNone(self.view('2')['pair']['place'])
        self.now += timedelta(seconds=1)
        self.advance()
        self.assertEqual(self.view('2')['pair']['place'], self.point)

    def test_next_slots_cross_midnight_and_limit_selection_to_24(self):
        late = self.now.replace(hour=23, minute=45)
        slots = game.next_slots(late)
        midnight = (late + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
        self.assertEqual(slots, [(midnight + timedelta(minutes=30 * i)).isoformat() for i in range(24)])

        self.draw()
        for actor in ('1', '2'):
            self.move(actor, **self.point)
        self.now += timedelta(seconds=3)
        self.advance()
        unavailable = game.next_slots(self.now + timedelta(minutes=30))[-1]
        with self.assertRaises(DatingActionError):
            self.act('1', 'select_slots', slots=[unavailable])

    def test_confirmation_tracks_earliest_choice_and_rejection_releases_both(self):
        self.draw()
        for actor in ('1', '2'):
            self.move(actor, **self.point)
        self.now += timedelta(seconds=5)
        self.advance()
        early, middle, late = self.view('1')['pair']['available_slots'][:3]
        self.act('1', 'select_slots', slots=[early, middle, late])
        self.act('2', 'select_slots', slots=[early, middle, late])
        self.act('1', 'confirm', slot=early, place=self.point)
        self.act('2', 'select_slots', slots=[early, middle])
        self.assertTrue(self.view('1')['pair']['my_confirmed'])
        self.act('2', 'select_slots', slots=[middle])
        self.assertFalse(self.view('1')['pair']['my_confirmed'])
        with self.assertRaises(DatingActionError):
            self.act('2', 'confirm', slot=early, place=self.point)
        self.act('1', 'confirm', slot=middle, place=self.point)
        with self.assertRaises(DatingActionError):
            self.act('1', 'answer', yes=True)
        self.act('2', 'confirm', slot=middle, place=self.point)
        self.assertEqual(self.view('1')['pair']['stage'], 'followup')
        self.assertEqual(self.view('1')['pair']['earliest_slot'], middle)
        self.act('1', 'answer', yes=True)
        self.assertFalse(self.view('2')['pair']['my_showed_interest'])
        with self.assertRaises(DatingActionError):
            self.act('2', 'join', **self.point)
        self.act('1', 'answer', yes=False)
        for actor in ('1', '2'):
            self.assertEqual(self.view(actor)['pair']['close_reason'], 'followup_declined')
            self.assertFalse(self.view(actor)['joined'])
            self.act(actor, 'join', **self.point)

    def test_one_way_like_clears_without_pair(self):
        for actor in ('1', '2'):
            self.act(actor, 'join', **self.point)
        self.act('1', 'like', person_id=self.view('1')['participants'][0]['person_id'])
        self.now += timedelta(minutes=5)
        self.advance()
        for actor in ('1', '2'):
            self.assertIsNone(self.view(actor)['pair'])
            self.assertFalse(self.view(actor)['joined'])

    def test_two_yes_reopen_same_participants_with_fresh_pair_id(self):
        self.draw()
        for actor in ('1', '2'):
            self.move(actor, **self.point)
        self.now += timedelta(seconds=5)
        self.advance()
        first_pair = self.view('1')['pair']
        slot = first_pair['available_slots'][0]
        for actor in ('1', '2'):
            self.act(actor, 'select_slots', slots=[slot])
        for actor in ('1', '2'):
            self.act(actor, 'confirm', slot=slot, place=self.point)
        for actor in ('1', '2'):
            self.act(actor, 'answer', yes=True)
        repeated = self.view('1')['pair']
        self.assertNotEqual(repeated['id'], first_pair['id'])
        self.assertEqual(self.view('2')['pair']['id'], repeated['id'])
        self.assertEqual(repeated['stage'], 'place')
        self.assertEqual(repeated['my_slots'], [])
        self.assertFalse(repeated['my_showed_interest'])
        with self.assertRaises(DatingActionError):
            self.act('1', 'movement_started', pair_id=first_pair['id'])

    def test_expired_pair_requires_explicit_reentry(self):
        self.draw()
        self.now += timedelta(minutes=5)
        self.advance()
        self.assertEqual(self.view('1')['pair']['close_reason'], 'round_timeout')
        self.assertFalse(self.view('1')['joined'])
        self.act('1', 'join', **self.point)
        self.assertTrue(self.view('1')['joined'])

    def test_block_erases_pair_details_and_rejoin_prunes_receipt(self):
        self.draw()
        for actor in ('1', '2'):
            self.move(actor, **self.point)
        self.now += timedelta(seconds=5)
        self.advance()
        pair_id = self.view('1')['pair']['id']
        slot = self.view('1')['pair']['available_slots'][0]
        self.act('1', 'select_slots', slots=[slot])
        self.act('1', 'block')
        self.assertEqual(self.state['pairs'][pair_id], {
            'id': pair_id, 'people': ['1', '2'], 'stage': 'closed',
            'deadline_at': None, 'close_reason': 'unavailable',
        })
        self.assertEqual(self.view('2')['game_point'], self.point)
        self.act('1', 'join', **self.point)
        self.assertIsNone(self.view('1')['pair'])
        self.assertEqual(self.view('2')['pair']['id'], pair_id)
        with self.assertRaises(DatingActionError):
            self.act('2', 'cancel', pair_id=pair_id)
        with self.assertRaises(DatingActionError):
            self.act('2', 'block', pair_id=pair_id)
        self.assertTrue(self.view('1')['joined'])
        self.act('2', 'join', **self.point)
        self.assertNotIn(pair_id, self.state['pairs'])
        self.assertEqual(self.view('1')['participants'], [])
        self.assertEqual(self.view('2')['participants'], [])


@override_settings(TIME_ZONE='UTC', USE_TZ=False, SEND_TO_TELEGRAM=False,
                   TELEGRAM_BOT_USERNAME='dating_test_bot')
class DatingGameAPITest(DjangoTestCase):
    base = '/api/group/evening/dating/'
    url = base + 'lobby/'

    def setUp(self):
        self.client = APIClient()
        geocode = patch('app.models.GeoPointAddressModel.coordinates_to_address', return_value=None)
        geocode.start()
        self.addCleanup(geocode.stop)
        self.first = self.create_user('first')
        self.second = self.create_user('second')
        self.observer = self.create_user('observer')
        timer = patch('users.dating_game_api.timezone.now', return_value=datetime(2026, 12, 13, 18))
        self.clock = timer.start()
        self.addCleanup(timer.stop)

    def create_user(self, username):
        user = get_user_model().objects.create_user(username=username)
        Profile.objects.get_or_create(user=user)
        return user

    def read(self, user):
        self.client.force_authenticate(user)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200, response.data)
        return response.data

    def post(self, user, action, status=200, **data):
        self.client.force_authenticate(user)
        response = self.client.post(self.url, {'action': action, **data}, format='json')
        self.assertEqual(response.status_code, status, response.data)
        return response.data

    def join(self, user, closes_at):
        return self.post(
            user, 'join', round_closes_at=closes_at, latitude=52.52, longitude=13.405,
            dob='2001-12-13', gender='female' if user == self.first else 'male',
        )

    def test_open_for_one_viewer_persists_across_requests(self):
        closes_at = self.read(self.first)['round_closes_at']
        self.join(self.first, closes_at)
        self.join(self.second, closes_at)
        target = self.read(self.first)['participants'][0]['person_id']
        self.assertFalse(self.read(self.first)['participants'][0]['opened'])
        self.post(self.first, 'open', round_closes_at=closes_at, person_id=target)
        self.assertTrue(self.read(self.first)['participants'][0]['opened'])
        self.assertFalse(self.read(self.second)['participants'][0]['opened'])

    def test_completed_age_and_gender_follow_main_profile_edits(self):
        from app.models import UnclearDate

        profile = Profile.objects.get(user=self.first)
        profile.gender = 'f'
        profile.dob = UnclearDate.from_str_safe('2001-12-14', format='ymd')
        profile.save()
        state = self.read(self.first)
        self.assertEqual(state['profile']['age'], 24)
        self.assertEqual(state['profile']['dob'], '2001-12-14')
        closes_at = state['round_closes_at']
        state = self.post(self.first, 'join', round_closes_at=closes_at, latitude=52.52, longitude=13.405)
        self.assertEqual(state['profile']['gender'], 'female')
        self.join(self.second, closes_at)

        self.client.force_authenticate(self.first)
        response = self.client.put('/api/profile', {
            'uuid': str(profile.uuid), 'gender': 'm', 'dob': '13.12.2000',
        }, format='json')
        self.assertEqual(response.status_code, 200, response.data)
        state = self.read(self.first)
        self.assertEqual(state['profile']['age'], 26)
        self.assertEqual(state['profile']['gender'], 'male')
        participant = self.read(self.second)['participants'][0]
        self.assertEqual(participant['age'], 26)
        self.assertEqual(participant['gender'], 'male')
        self.assertEqual(participant['dob'], '2000-12-13')

    def test_join_completes_only_missing_profile_fields(self):
        from app.models import UnclearDate

        profile = Profile.objects.get(user=self.first)
        profile.gender = 'm'
        profile.dob = UnclearDate.from_str_safe('2001-12', format='ymd')
        profile.save()
        state = self.read(self.first)
        self.assertEqual(state['profile']['dob'], '2001-12')
        self.assertIsNone(state['profile']['age'])
        self.assertEqual(state['profile']['gender'], 'male')
        point = {'latitude': 52.52, 'longitude': 13.405}
        closes_at = state['round_closes_at']

        self.post(self.first, 'join', 400, round_closes_at=closes_at, dob='2001-11-14', **point)
        self.post(self.first, 'join', 400, round_closes_at='expired', dob='2001-12-14', **point)
        profile.refresh_from_db()
        self.assertEqual(profile.dob.str_safe(format='ymd'), '2001-12')
        self.assertEqual(profile.gender, 'm')

        state = self.post(self.first, 'join', round_closes_at=closes_at, dob='2001-12-14',
            gender='female', age=90, **point)
        profile.refresh_from_db()
        self.assertEqual(profile.dob.str_safe(format='ymd'), '2001-12-14')
        self.assertEqual(profile.gender, 'm')
        self.assertEqual(state['profile']['age'], 24)
        self.assertEqual(state['profile']['gender'], 'male')

    def test_explicit_publication_private_like_retry_and_pair_authorization(self):
        anonymous = self.client.get(self.url)
        self.assertIn(anonymous.status_code, (401, 403))
        initial = self.read(self.first)
        closes_at = initial['round_closes_at']
        self.assertIsNone(self.read(self.observer)['game_point'])
        self.assertEqual(self.read(self.observer)['participant_count'], 0)
        self.post(self.first, 'join', status=400, round_closes_at=closes_at,
                  age=25, gender='other', latitude=52.52, longitude=13.405)
        with self.captureOnCommitCallbacks() as callbacks:
            self.join(self.first, closes_at)
        self.assertEqual(len(callbacks), 2)
        self.assertEqual(self.read(self.observer)['participant_count'], 1)
        self.assertEqual(self.read(self.observer)['participants'], [])
        self.join(self.second, closes_at)
        for actor in (self.first, self.second):
            target = self.read(actor)['participants'][0]['person_id']
            with self.captureOnCommitCallbacks() as quiet:
                for _ in range(2):
                    self.post(actor, 'like', round_closes_at=closes_at, person_id=target)
            self.assertEqual(quiet, [])

        self.clock.return_value += timedelta(minutes=5)
        pair = self.read(self.first)['pair']
        self.assertEqual(pair['stage'], 'place')
        self.assertEqual(self.read(self.second)['pair']['id'], pair['id'])
        self.assertIsNone(self.read(self.observer)['pair'])
        self.post(self.observer, 'cancel', status=400, pair_id=pair['id'])
        self.post(self.first, 'join', status=400, round_closes_at=closes_at,
                  latitude=52.52, longitude=13.405)

    def test_failed_first_entry_notification_logs_without_personal_data(self):
        from .dating_game_api import notify_first_entry
        with patch('users.dating_game_api.TelegramApiMixin.send_to_telegram', return_value=False):
            with self.assertLogs('users.dating_game_api', level='WARNING') as logs:
                notify_first_entry(self.first)
        self.assertEqual(logs.output, ['WARNING:users.dating_game_api:First lobby entry notification could not be delivered'])

    def test_links_and_date_of_birth_are_shown_only_for_visible_joined_participants(self):
        Oauth.objects.create(user=self.second, provider=Oauth.PROVIDER_TELEGRAM, uid='123456', username='second_telegram')
        closes_at = self.read(self.first)['round_closes_at']
        self.join(self.second, closes_at)
        self.assertEqual(self.read(self.observer)['participants'], [])
        joined = self.post(self.first, 'join', round_closes_at=closes_at, latitude=52.52, longitude=13.405,
                           dob='2009-12-13', gender='female')
        self.assertEqual(joined['profile']['age'], 17)
        card = self.read(self.first)['participants'][0]
        self.assertEqual(card['dob'], '2001-12-13')
        self.assertEqual(card['age'], 25)
        self.assertEqual(card['telegram_profile_url'], 'https://t.me/second_telegram')
        self.assertIn('bot_profile_url', card)
        self.assertEqual(card['profile_uuid'], str(self.second.profile.uuid))
        Oauth.objects.create(user=self.observer, provider=Oauth.PROVIDER_TELEGRAM, uid='654321', username='observer_telegram')
        self.join(self.observer, closes_at)
        cards = {item['telegram_profile_url']: item for item in self.read(self.first)['participants']}
        self.assertEqual(set(cards), {'https://t.me/second_telegram', 'https://t.me/observer_telegram'})
        self.post(self.first, 'block', round_closes_at=closes_at,
                  person_id=cards['https://t.me/observer_telegram']['person_id'])
        self.assertEqual(self.read(self.first)['participants'][0]['telegram_profile_url'],
                         'https://t.me/second_telegram')
        self.post(self.second, 'leave', round_closes_at=closes_at)
        self.assertEqual(self.read(self.first)['participants'], [])

    def test_profile_point_updates_and_removal_leave_the_lobby(self):
        closes_at = self.read(self.first)['round_closes_at']
        self.join(self.first, closes_at)
        self.join(self.second, closes_at)
        profile = Profile.objects.get(user=self.first)
        self.assertEqual(float(profile.latitude), 52.52)
        profile.put_geodata(50.0, 10.0)
        self.assertEqual(self.read(self.second)['participants'][0]['latitude'], 50.0)
        profile.put_geodata(None, None)
        self.assertFalse(self.read(self.first)['joined'])
        self.assertIsNone(self.read(self.first)['game_point'])
        self.assertEqual(self.read(self.second)['participants'], [])

    def test_cancellation_reveals_only_the_cancelling_profile_to_the_other_participant(self):
        closes_at = self.read(self.first)['round_closes_at']
        for user in (self.first, self.second):
            self.join(user, closes_at)
        for user in (self.first, self.second):
            other = self.read(user)['participants'][0]['person_id']
            self.post(user, 'like', round_closes_at=closes_at, person_id=other)
        self.clock.return_value += timedelta(minutes=5)
        pair_id = self.read(self.first)['pair']['id']
        for user in (self.first, self.second):
            self.post(user, 'movement_started', pair_id=pair_id)
            self.post(user, 'position', pair_id=pair_id, latitude=52.52, longitude=13.405)
        self.clock.return_value += timedelta(seconds=5)
        pair = self.read(self.first)['pair']
        slot = pair['available_slots'][0]
        for user in (self.first, self.second):
            self.post(user, 'select_slots', pair_id=pair_id, slots=[slot])
        for user in (self.first, self.second):
            self.post(user, 'confirm', pair_id=pair_id, slot=slot, place=pair['place'])
        self.post(self.first, 'cancel', pair_id=pair_id, status=400)
        self.assertNotIn('cancelled_by', self.read(self.second)['pair'])
        own = self.post(self.first, 'cancel', pair_id=pair_id, confirm_disclosure=True)
        self.assertNotIn('cancelled_by', own['pair'])
        with patch('users.dating_game_api.TelegramApiMixin.get_deeplink', return_value='https://t.me/DoveraBot?start=first') as get_deeplink:
            peer = self.read(self.second)['pair']
        self.assertEqual(peer['cancelled_by'], str(self.first.profile.uuid))
        self.assertEqual(peer['cancelled_profile_url'], 'https://t.me/DoveraBot?start=first')
        get_deeplink.assert_called_once_with(self.first)
        self.assertNotIn('cancelled_profile_url', own['pair'])
        self.assertIsNone(self.read(self.observer)['pair'])

    def test_requires_main_profile_gender_and_full_date_of_birth(self):
        initial = self.read(self.first)
        self.assertIsNone(initial['profile']['gender'])
        self.assertIsNone(initial['profile']['dob'])
        self.assertIsNone(initial['profile']['age'])
        entry = dict(round_closes_at=initial['round_closes_at'], latitude=52.52, longitude=13.405)
        self.post(self.first, 'join', status=400, age=25, gender='male', **entry)
        self.post(self.first, 'join', status=400, dob='2001-12-13', **entry)
        self.post(self.first, 'join', status=400, gender='other', dob='2001-12-13', **entry)
        for dob in ('2001-12', '2001-02-29', '2026-12-14', '2026-12-13', '1905-12-13'):
            with self.subTest(dob=dob):
                self.post(self.first, 'join', status=400, gender='male', dob=dob, **entry)
        profile = Profile.objects.get(user=self.first)
        self.assertIsNone(profile.dob)
        self.assertIsNone(profile.gender)
        joined = self.post(self.first, 'join', gender='male', dob='2001-12-13', **entry)
        self.assertEqual(joined['profile']['gender'], 'male')
        self.assertEqual(joined['profile']['age'], 25)
        self.post(self.first, 'report', status=400, round_closes_at=initial['round_closes_at'])

    def test_invitation_area_requires_visible_point_and_never_returns_exact_coordinates(self):
        self.client.force_authenticate(self.first)
        invitation = self.client.post(self.base + 'invite/', {'current_lobby': True}, format='json')
        url = self.base + f"invite/{invitation.data['start_param']}/"
        self.client.force_authenticate(self.second)
        self.assertIsNone(self.client.get(url).data['inviter']['area'])
        self.first.profile.put_geodata(52.521234, 13.406789)
        preview = self.client.get(url)
        self.assertEqual(preview.status_code, 200)
        self.assertEqual(preview.data['inviter']['area'], {'latitude': 52.525, 'longitude': 13.425})
        self.first.profile.put_geodata(52.525, 13.425)
        self.assertIsNone(self.client.get(url).data['inviter']['area'])
        from contact.models import CurrentState
        CurrentState.objects.create(user_from=self.second, user_to=self.first,
                                    attitude=CurrentState.MISTRUST, is_reverse=False)
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_current_invitation_crosses_midnight_and_attributes_join(self):
        self.client.force_authenticate(self.first)
        scope = {'current_lobby': True}
        invite = self.client.post(self.base + 'invite/', scope, format='json')
        self.assertIn(invite.status_code, (200, 201), invite.data)
        self.assertNotIn('date', invite.data)
        self.clock.return_value += timedelta(days=1)
        repeated = self.client.post(self.base + 'invite/', scope, format='json')
        self.assertEqual(repeated.data['start_param'], invite.data['start_param'])
        preview = self.base + f"invite/{invite.data['start_param']}/"
        self.client.force_authenticate(self.second)
        accepted = self.client.post(preview, {}, format='json')
        self.assertEqual(accepted.status_code, 200, accepted.data)
        self.assertNotIn('event_id', accepted.data)
        self.assertNotIn('date', accepted.data)
        record = DatingInvitationAcceptance.objects.get(recipient=self.second.profile)
        self.assertIsNone(record.date)
        self.assertIsNone(record.joined_at)
        closes_at = self.read(self.second)['round_closes_at']
        with patch('users.dating_game_api.TelegramApiMixin.send_to_telegram') as send:
            with self.captureOnCommitCallbacks(execute=True):
                self.join(self.second, closes_at)
                self.post(self.second, 'leave', round_closes_at=closes_at)
                self.join(self.second, closes_at)
            send.assert_called_once()
            self.assertEqual(send.call_args.kwargs['user'], self.first)
        record.refresh_from_db()
        self.assertIsNotNone(record.joined_at)
        self.client.force_authenticate(self.first)
        self.assertEqual(self.client.delete(self.base + 'invite/?current_lobby=1').status_code, 204)
        reissued = self.client.post(self.base + 'invite/', scope, format='json')
        self.assertNotEqual(reissued.data['start_param'], invite.data['start_param'])
        self.client.force_authenticate(self.second)
        self.assertEqual(self.client.get(preview).status_code, 404)
        accepted = self.client.post(self.base + f"invite/{reissued.data['start_param']}/", {}, format='json')
        self.assertEqual(accepted.status_code, 200, accepted.data)
        with patch('users.dating_game_api.TelegramApiMixin.send_to_telegram') as send:
            with self.captureOnCommitCallbacks(execute=True):
                self.join(self.second, closes_at)
            send.assert_not_called()
        self.assertEqual(DatingInvitationAcceptance.objects.filter(recipient=self.second.profile,
                                                                   joined_at__isnull=False).count(), 1)
