from datetime import datetime, timedelta, timezone
from unittest import TestCase

from django.test import TestCase as DjangoTestCase

from . import dating_game
from .dating_round import DatingActionError


class IgnitePlaceTest(TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 21, 12, tzinfo=timezone.utc)
        deadline = self.now + timedelta(hours=1)
        people = {
            member: {'point': {'latitude': 52.52, 'longitude': 13.4}, 'pair_id': 'pair', 'active': False}
            for member in ('a', 'b')
        }
        self.pair = {'id': 'pair', 'people': list(people)}
        dating_game.start_place(self.pair, people, deadline)
        self.state = {'people': people, 'pairs': {'pair': self.pair}, 'round_closes_at': deadline.isoformat()}
        self.venue = {'id': 'osm:node:123', 'title': 'Hall', 'lat': 52.52, 'lon': 13.4, 'kind': 'osm'}
        self.pair['places'] = [self.venue]

    @staticmethod
    def allowed(first, second):
        return True

    def action(self, actor, action, **data):
        dating_game.act(
            self.state, actor, {'pair_id': 'pair', 'action': action, **data}, self.now, self.allowed, None,
        )

    def view(self, actor):
        return dating_game.view(self.state, actor, self.now, self.allowed)['pair']

    def test_toggles_are_private_until_first_common_choice(self):
        choice = self.venue['id']
        self.action('a', 'toggle_place', place_id=choice)
        self.assertEqual(self.view('a')['lit_place_ids'], [choice])
        self.assertEqual(self.view('b')['lit_place_ids'], [])
        self.assertIsNone(self.view('b')['matched_place_id'])
        self.action('a', 'toggle_place', place_id=choice)
        self.action('b', 'toggle_place', place_id=choice)
        self.assertEqual(self.view('a')['stage'], 'place')

        self.action('a', 'toggle_place', place_id=choice)
        for member in ('a', 'b'):
            view = self.view(member)
            self.assertEqual(view['matched_place_id'], choice)
            self.assertEqual(view['stage'], 'time')
            self.assertEqual(view['place'], {'latitude': 52.52, 'longitude': 13.4})
        with self.assertRaises(DatingActionError):
            self.action('a', 'toggle_place', place_id=choice)

        slot = self.view('a')['available_slots'][0]
        for member in ('a', 'b'):
            self.action(member, 'select_slots', slots=[slot])
        for member in ('a', 'b'):
            self.action(member, 'confirm', slot=slot, place=self.view(member)['place'])
        self.assertEqual(self.view('b')['stage'], 'followup')

    def test_candidate_validation_fallback_and_deadline(self):
        with self.assertRaises(DatingActionError):
            self.action('a', 'toggle_place', place_id='fake')
        with self.assertRaises(DatingActionError):
            self.action('a', 'movement_started')
        self.pair['places'] = []
        self.action('a', 'movement_started')
        self.action('a', 'position', latitude=52.53, longitude=13.4)
        self.assertEqual(self.view('a')['my_position'], {'latitude': 52.53, 'longitude': 13.4})
        dating_game.advance(self.state, self.now + timedelta(hours=1), self.allowed, 'a')
        self.assertEqual(self.view('a')['close_reason'], 'round_timeout')

    def test_revoked_event_cannot_be_confirmed(self):
        from unittest.mock import patch

        from . import dating_access, dating_game_api

        self.venue.update(id='event:123', kind='event')
        for member in self.pair['people']:
            self.action(member, 'toggle_place', place_id=self.venue['id'])
        with (
            patch.object(dating_game_api, 'get_user_model') as user_model,
            patch.object(dating_game_api, 'restricted_people', return_value=set()),
            patch.object(dating_access, 'public_events') as events,
        ):
            user_model.return_value.objects.in_bulk.return_value = {1: object(), 2: object()}
            events.return_value.filter.return_value.iterator.return_value = iter(())
            dating_game_api.refresh_places(self.pair, self.state, [], self.now)
        self.assertEqual(self.view('a')['close_reason'], 'unavailable')

    def test_event_likes_are_private_hints(self):
        from unittest.mock import patch

        from .dating_game_api import add_private_place_hints
        from .models import MeetupPlaceMark

        self.venue.update(id='event:123', kind='event')
        first, second = self.view('a'), self.view('b')
        with patch.object(MeetupPlaceMark.objects, 'filter') as marks:
            marks.return_value.values_list.side_effect = [['123'], []]
            add_private_place_hints(first, 'a')
            marks.assert_called_once_with(user='a', event__public_id__in=['123'], liked=True)
            add_private_place_hints(second, 'b')
            self.assertEqual(marks.call_args.kwargs['user'], 'b')
        self.assertTrue(first['places'][0]['liked'])
        self.assertFalse(second['places'][0]['liked'])
        self.assertNotIn('liked', self.venue)
        self.assertIsNone(self.pair['matched_place_id'])

    def test_suppressed_coordinate_cannot_be_agreed_with_free_movement(self):
        self.pair['suppressed_places'] = [self.venue]
        self.pair['places'] = []
        for member in self.pair['people']:
            self.action(member, 'movement_started')
            self.action(member, 'position', latitude=52.52, longitude=13.4)
        self.assertEqual(self.pair['stage'], 'place')
        self.assertIsNone(self.pair['overlap_started_at'])
        self.assertNotIn('suppressed_places', self.view('a'))

    def test_only_earlier_active_reservations_can_suppress(self):
        from .dating_game_api import earlier_reservations

        self.pair['reservation_order'] = 2
        self.state['pairs']['other'] = other = {
            'people': ['1', '2'], 'stage': 'time', 'reservation_order': 1,
            'place': {'latitude': 52.52, 'longitude': 13.4},
            'deadline_at': (self.now + timedelta(hours=1)).isoformat(),
        }
        source, = earlier_reservations(self.state, self.pair, {2}, self.now)
        self.pair['suppressed_places'] = [source]
        self.assertTrue(dating_game.place_suppressed(self.pair, other['place'], 'osm:way:42'))
        self.assertEqual(list(earlier_reservations(self.state, self.pair, {3}, self.now)), [])
        other['reservation_order'] = 3
        self.assertEqual(list(earlier_reservations(self.state, self.pair, {2}, self.now)), [])
        del other['reservation_order']
        self.assertEqual(list(earlier_reservations(self.state, self.pair, {2}, self.now)), [source])
        other.update(stage='followup', earliest_slot=(self.now - timedelta(hours=1)).isoformat())
        self.assertEqual(list(earlier_reservations(self.state, self.pair, {2}, self.now)), [])

    def test_event_excluded_by_either_participant_suppresses_osm_alias_for_round(self):
        from types import SimpleNamespace
        from unittest.mock import patch

        from . import dating_access, dating_game_api

        event = SimpleNamespace(pk=123, public_id='123', title='Hall', latitude=52.52, longitude=13.4)
        safe = dict(self.venue, id='osm:node:124', lat=52.521)
        self.pair['places'] = None
        with (
            patch.object(dating_game_api, 'get_user_model') as user_model,
            patch.object(dating_game_api, 'restricted_people', return_value=set()),
            patch.object(dating_access, 'public_events') as events,
            patch.object(dating_access, 'visible_events') as visible,
        ):
            user_model.return_value.objects.in_bulk.return_value = {1: object(), 2: object()}
            events.return_value.filter.return_value.iterator.side_effect = lambda: iter([event])
            visible.return_value.filter.return_value.filter.return_value.values_list.side_effect = [[], [123]]
            dating_game_api.refresh_places(self.pair, self.state, [self.venue, safe], self.now)
            dating_game_api.refresh_places(self.pair, self.state, [self.venue, safe], self.now)
        self.assertEqual(self.view('a')['places'], [safe])
        self.assertEqual(self.view('b')['places'], [safe])
        self.assertTrue(dating_game.place_suppressed(self.pair, {'latitude': 52.52, 'longitude': 13.4}))

    def test_osm_uses_coarse_query_and_includes_public_cafes_and_museums(self):
        import json
        from unittest.mock import patch
        from urllib.parse import parse_qs, urlsplit

        from django.core.cache import cache

        from .dating_game_api import osm_venues

        cache.delete('dating-venues-v2:2626:670')
        elements = [
            {'type': 'node', 'id': 1, 'lat': 52.52, 'lon': 13.4, 'tags': {'name': 'Cafe', 'amenity': 'cafe'}},
            {'type': 'node', 'id': 2, 'lat': 52.52, 'lon': 13.4, 'tags': {'name': 'Museum', 'tourism': 'museum'}},
        ]
        with patch('urllib.request.urlopen') as fetch:
            fetch.return_value.__enter__.return_value.read.return_value = json.dumps({'elements': elements}).encode()
            self.assertEqual([place['title'] for place in osm_venues(2626, 670)], ['Cafe', 'Museum'])
        query = parse_qs(urlsplit(fetch.call_args.args[0]).query)['data'][0]
        self.assertIn('around:5100,52.53,13.41', query)
        self.assertIn('["amenity"="cafe"]', query)
        self.assertIn('["tourism"="museum"]', query)
        self.assertNotIn('["events_venue"="yes"]', query)
        self.assertEqual(query.count('out center qt 100'), 2)

    def test_osm_partial_read_keeps_event_fallback_available(self):
        from http.client import IncompleteRead
        from unittest.mock import patch

        from django.core.cache import cache

        from .dating_game_api import osm_venues

        cache.delete('dating-venues-v2:2626:671')
        with patch('urllib.request.urlopen') as fetch:
            fetch.return_value.__enter__.return_value.read.side_effect = IncompleteRead(b'{')
            self.assertEqual(osm_venues(2626, 671), [])
            self.assertEqual(osm_venues(2626, 671), [])
            fetch.assert_called_once()


class IgnitePlaceDataTest(DjangoTestCase):
    def test_public_event_hints_and_bilateral_exclusions_use_stored_marks(self):
        from django.contrib.auth import get_user_model

        from .dating_game_api import add_private_place_hints, refresh_places
        from .models import MeetupAssignment, MeetupEvent, MeetupPersonMark, MeetupPlaceMark

        users = get_user_model().objects
        first, second, organizer, blocked_organizer, blocked_guest = [
            users.create_user(username=username)
            for username in ('first', 'second', 'organizer', 'blocked_organizer', 'blocked_guest')
        ]
        public, excluded, host, guest = [
            MeetupEvent.objects.create(
                owner=owner, title=title, address=title, enabled=True,
                latitude=52.52 + offset * 0.001, longitude=13.4,
            )
            for offset, (title, owner) in enumerate((
                ('public', organizer), ('excluded', organizer), ('host', blocked_organizer), ('guest', organizer),
            ))
        ]
        now = datetime(2026, 12, 21, 12, tzinfo=timezone.utc)
        MeetupPlaceMark.objects.create(user=first, event=public, liked=True)
        MeetupPlaceMark.objects.create(user=second, event=excluded, excluded=True)
        MeetupPersonMark.objects.create(user=blocked_organizer, target=first, excluded=True)
        MeetupPersonMark.objects.create(user=second, target=blocked_guest, excluded=True)
        MeetupAssignment.objects.create(user=blocked_guest, event=guest, assigned_at=now)

        members = [str(user.pk) for user in (first, second)]
        people = {
            member: {'point': {'latitude': 52.52, 'longitude': 13.4}, 'pair_id': 'pair', 'active': False}
            for member in members
        }
        pair = {'id': 'pair', 'people': members}
        dating_game.start_place(pair, people, now + timedelta(hours=1))
        state = {'people': people, 'pairs': {'pair': pair}, 'round_closes_at': pair['deadline_at']}
        refresh_places(pair, state, [], now)

        for actor, user, liked in zip(members, (first, second), (True, False)):
            view = dating_game.view(state, actor, now, lambda *_: True)['pair']
            add_private_place_hints(view, user)
            self.assertEqual([(place['id'], place['liked']) for place in view['places']], [
                (f'event:{public.public_id}', liked),
            ])
            self.assertEqual(view['lit_place_ids'], [])
        self.assertEqual({place['id'] for place in pair['suppressed_places']}, {
            f'event:{event.public_id}' for event in (excluded, host, guest)
        })
