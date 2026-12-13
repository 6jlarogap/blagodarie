from datetime import datetime, timedelta
from secrets import randbelow, token_urlsafe

from networkx import Graph, max_weight_matching


PAIR_RESPONSE = timedelta(minutes=5)
OWNER_RESPONSE = timedelta(minutes=1)
ROUND_LENGTH = timedelta(minutes=5)
MEETING_LENGTH = timedelta(minutes=30)
TIME_STEP = timedelta(minutes=15)


class DatingActionError(ValueError):
    pass


def participant(now):
    return {
        'opened': [], 'liked': [], 'active': True, 'joined_at': now.isoformat(),
        'lobby_id': token_urlsafe(12), 'entry_events': [],
    }


def boundary(starts_at, now):
    elapsed = max(now - starts_at, timedelta())
    return starts_at + ROUND_LENGTH * (elapsed // ROUND_LENGTH + 1)


def venue_times(starts_at, ends_at, now):
    remainder = timedelta(minutes=starts_at.minute % 15, seconds=starts_at.second,
                          microseconds=starts_at.microsecond)
    start = starts_at if not remainder else starts_at + TIME_STEP - remainder
    while start + MEETING_LENGTH <= ends_at:
        if start > now + OWNER_RESPONSE:
            yield start.isoformat()
        start += TIME_STEP


def compatible(first, second):
    return (
        first['gender'] in second['looking_for']
        and second['gender'] in first['looking_for']
    )


def transition(state, pair, stage, now, deadline=None):
    pair.update(stage=stage, deadline=deadline.isoformat() if deadline else None)
    state.setdefault('history', []).append({
        'pair_id': pair['id'], 'stage': stage, 'at': now.isoformat(),
    })


def select_pairs(people, allowed, previously_paired, priorities=None):
    active = sorted(
        (person_id for person_id, person in people.items() if person['active']),
        key=lambda person_id: (people[person_id]['joined_at'], person_id),
    )
    ranking = {person_id: len(active) - index for index, person_id in enumerate(active)}
    waiting_base = len(active) * (len(active) + 1) // 2 + 1
    favorite_base = len(active) // 2 + 1
    edges = {}
    for index, first in enumerate(active):
        for second in active[index + 1:]:
            if frozenset((first, second)) in previously_paired:
                continue
            first_likes = second in people[first]['liked']
            second_likes = first in people[second]['liked']
            if not (first_likes or people[first].get('expanded')):
                continue
            if not (second_likes or people[second].get('expanded')):
                continue
            if allowed(first, second):
                favorite_both, favorite_one, distance = priorities(first, second) if priorities else (0, 0, 0)
                # Each base exceeds the largest possible sum in the next priority.
                weight = int(first_likes and second_likes) * waiting_base + ranking[first] + ranking[second]
                weight = (weight * favorite_base + favorite_both) * favorite_base + favorite_one
                edges[first, second] = weight, distance

    def choose(distance_limit=None):
        graph = Graph()
        graph.add_weighted_edges_from(
            (first, second, weight)
            for (first, second), (weight, distance) in edges.items()
            if distance_limit is None or distance <= distance_limit
        )
        return [
            tuple(sorted(pair, key=ranking.__getitem__, reverse=True))
            for pair in max_weight_matching(graph, maxcardinality=True)
        ]

    pairs = choose()
    if priorities and pairs:
        # Find the smallest worst distance that preserves all higher priorities.
        best_weight = sum(edges[pair][0] for pair in pairs)
        best_count = len(pairs)
        distances = sorted({distance for _, distance in edges.values()})
        low, high = 0, len(distances) - 1
        while low < high:
            middle = (low + high) // 2
            candidate = choose(distances[middle])
            if len(candidate) == best_count and sum(edges[pair][0] for pair in candidate) == best_weight:
                pairs = candidate
                high = middle
            else:
                low = middle + 1

    return tuple(sorted(pairs, key=lambda pair: -ranking[pair[0]]))


def advance(state, now, closes_at, allowed, match_allowed=None, priorities=None):
    people = state.setdefault('people', {})
    pairs = state.setdefault('pairs', {})
    closure = closes_at.isoformat()
    if now >= closes_at and state.get('last_closure') != closure:
        state['last_closure'] = closure
        previous = {frozenset(pair['people']) for pair in pairs.values()}
        selected = ()
        if now < closes_at + PAIR_RESPONSE:
            selected = select_pairs(people, match_allowed or allowed, previous, priorities)
        for first, second in selected:
            pair_id = token_urlsafe(12)
            pair = {
                'id': pair_id, 'people': [first, second], 'accepted': [], 'votes': {},
                'created_at': now.isoformat(),
            }
            pairs[pair_id] = pair
            transition(state, pair, 'offered', now, closes_at + PAIR_RESPONSE)
        active = [person_id for person_id, person in people.items() if person['active']]
        if active:
            state.setdefault('history', []).append({
                'stage': 'round_closed', 'at': closure,
                'unmatched': sorted(set(active) - {person_id for pair in selected for person_id in pair}),
            })
        for person in people.values():
            person['active'] = False

    for pair in pairs.values():
        if pair['stage'] not in {'cancelled', 'finished'} and not allowed(*pair['people']):
            pair.pop('code', None)
            pair['cancel_reason'] = 'incompatible'
            transition(state, pair, 'cancelled', now)
            continue
        if pair['stage'] == 'confirmed' and now >= datetime.fromisoformat(pair['time']) + MEETING_LENGTH:
            pair.pop('code', None)
            transition(state, pair, 'finished', now)
            continue
        deadline = pair['deadline']
        if deadline and now >= datetime.fromisoformat(deadline):
            if pair['stage'] == 'awaiting_owner':
                state.setdefault('paused_venues', []).append(pair['venue_id'])
                pair['cancel_reason'] = 'owner_timeout'
            else:
                pair['cancel_reason'] = 'round_timeout'
            transition(state, pair, 'cancelled', now)


def pair_action(state, pair, actor, action, now, *, is_owner=False, venue_id=None, time=None):
    stage = pair['stage']
    member = actor in pair['people']
    if action == 'accept_pair' and stage == 'offered' and member:
        if actor not in pair['accepted']:
            pair['accepted'].append(actor)
        if len(pair['accepted']) == 2:
            transition(state, pair, 'choosing', now, datetime.fromisoformat(pair['deadline']))
    elif action == 'vote' and stage == 'choosing' and member:
        pair['votes'][actor] = [venue_id, None]
        if len(pair['votes']) == 2 and all(vote[0] == venue_id for vote in pair['votes'].values()):
            pair.update(venue_id=venue_id, votes={})
            transition(state, pair, 'choosing_time', now, datetime.fromisoformat(pair['deadline']))
    elif action == 'vote' and stage == 'choosing_time' and member:
        pair['votes'][actor] = [venue_id, time]
        if len(pair['votes']) == 2 and all(vote == [venue_id, time] for vote in pair['votes'].values()):
            pair.update(venue_id=venue_id, time=time, requested_at=now.isoformat())
            transition(state, pair, 'awaiting_owner', now, now + OWNER_RESPONSE)
    elif action == 'owner_confirm' and stage == 'awaiting_owner' and is_owner:
        used_codes = {existing.get('code') for existing in state['pairs'].values()}
        code = f'{randbelow(1000000):06d}'
        while code in used_codes:
            code = f'{randbelow(1000000):06d}'
        pair['code'] = code
        transition(state, pair, 'confirmed', now)
    elif action == 'owner_decline' and stage == 'awaiting_owner' and is_owner:
        pair['cancel_reason'] = 'owner_decline'
        transition(state, pair, 'cancelled', now)
    elif (action == 'cancel' and member and stage != 'cancelled') or (
        action == 'decline_pair' and member and stage == 'offered'
    ):
        pair.pop('code', None)
        pair['cancel_reason'] = 'participant_cancelled'
        transition(state, pair, 'cancelled', now)
    else:
        raise DatingActionError('Action unavailable at this stage.')
