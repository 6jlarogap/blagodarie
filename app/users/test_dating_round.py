import unittest
from datetime import datetime, timedelta, timezone

from .dating_round import OWNER_RESPONSE, advance, pair_action, participant, select_pairs


NOW = datetime(2026, 12, 12, 18, 10, tzinfo=timezone.utc)


class DatingRoundTests(unittest.TestCase):
    def test_selects_two_pairs_when_first_available_edge_would_leave_one(self):
        people = {person_id: participant(NOW) for person_id in 'abcd'}
        people['a']['liked'] = ['b', 'c']
        people['b']['liked'] = ['a', 'd']
        people['c']['liked'] = ['a']
        people['d']['liked'] = ['b']
        self.assertEqual(select_pairs(people, lambda a, b: True, set()), (('a', 'c'), ('b', 'd')))

    def test_selects_all_pairs_in_a_large_dense_round(self):
        people = {str(person_id): participant(NOW) for person_id in range(32)}
        for person_id, person in people.items():
            person['liked'] = [other for other in people if other != person_id]

        pairs = select_pairs(people, lambda a, b: True, set(), lambda a, b: (0, 0, abs(int(a) - int(b))))

        self.assertEqual(len(pairs), 16)
        self.assertCountEqual([person_id for pair in pairs for person_id in pair], people)
        self.assertTrue(all(abs(int(a) - int(b)) == 1 for a, b in pairs))

    def test_expanded_does_not_override_denial_or_previous_pair(self):
        people = {person_id: {**participant(NOW), 'expanded': True} for person_id in 'ab'}
        self.assertEqual(select_pairs(people, lambda a, b: False, set()), ())
        self.assertEqual(select_pairs(people, lambda a, b: True, {frozenset('ab')}), ())

    def test_mutual_choice_and_owner_timeout(self):
        state = {'people': {key: {**participant(NOW), 'expanded': True} for key in 'ab'}}
        allow = lambda a, b: True
        advance(state, NOW, NOW, allow)
        pair = next(iter(state['pairs'].values()))
        self.assertFalse(any(person['active'] for person in state['people'].values()))
        pair_action(state, pair, 'a', 'accept_pair', NOW)
        pair_action(state, pair, 'b', 'accept_pair', NOW)
        pair_action(state, pair, 'a', 'vote', NOW, venue_id='venue')
        pair_action(state, pair, 'b', 'vote', NOW, venue_id='venue')
        self.assertEqual(pair['stage'], 'choosing_time')
        time = (NOW + timedelta(minutes=20)).isoformat()
        pair_action(state, pair, 'a', 'vote', NOW, venue_id='venue', time=time)
        pair_action(state, pair, 'b', 'vote', NOW, venue_id='venue', time=time)
        self.assertEqual(pair['stage'], 'awaiting_owner')
        advance(state, NOW + OWNER_RESPONSE, NOW, allow)
        self.assertEqual(pair['stage'], 'cancelled')
        self.assertEqual(state['paused_venues'], ['venue'])

    def test_new_denial_invalidates_a_confirmed_code(self):
        state = {'people': {key: {**participant(NOW), 'expanded': True} for key in 'ab'}}
        advance(state, NOW, NOW, lambda a, b: True)
        pair = next(iter(state['pairs'].values()))
        pair.update(stage='confirmed', code='123456', deadline=None, time=NOW.isoformat())
        advance(state, NOW, NOW, lambda a, b: False)
        self.assertEqual(pair['stage'], 'cancelled')
        self.assertNotIn('code', pair)
