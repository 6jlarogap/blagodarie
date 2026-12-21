from datetime import datetime, timedelta
from math import asin, atan2, cos, degrees, isfinite, radians, sin, sqrt
from secrets import randbelow, token_urlsafe

from .dating_round import (
    ROUND_LENGTH, DatingActionError,
    boundary, participant, select_pairs,
)


OVERLAP = timedelta(seconds=5)
SLOT = timedelta(minutes=30)


def point(data):
    latitude = data.get('latitude')
    longitude = data.get('longitude')
    for value, limit in ((latitude, 90), (longitude, 180)):
        if type(value) not in (int, float) or not -limit <= value <= limit or not isfinite(value):
            raise DatingActionError('Choose a point on the map.')
    return {'latitude': latitude, 'longitude': longitude}


def distance(first, second):
    first_lat, second_lat = (radians(item['latitude']) for item in (first, second))
    longitude = radians(second['longitude'] - first['longitude'])
    chord = sin((second_lat - first_lat) / 2) ** 2 + cos(first_lat) * cos(second_lat) * sin(longitude / 2) ** 2
    return 12742000 * asin(sqrt(min(chord, 1)))


def next_slots(now):
    start = now.replace(minute=now.minute // 30 * 30, second=0, microsecond=0)
    return [(start + SLOT * index).isoformat() for index in range(1, 25)]


def target_for(people, person_id):
    return next(
        (key for key, info in people.items() if info['active'] and info['lobby_id'] == person_id),
        None,
    )


def start_place(pair, people, deadline):
    positions = {}
    for member in pair['people']:
        origin = people[member]['point']
        latitude = radians(origin['latitude'])
        offset = (200 + randbelow(301)) / 6371000
        bearing = radians(randbelow(360))
        target = asin(sin(latitude) * cos(offset) + cos(latitude) * sin(offset) * cos(bearing))
        longitude_delta = atan2(sin(bearing) * sin(offset) * cos(latitude),
                                cos(offset) - sin(latitude) * sin(target))
        longitude = (origin['longitude'] + degrees(longitude_delta) + 180) % 360 - 180
        positions[member] = {'latitude': degrees(target), 'longitude': longitude}
    pair.update(
        stage='place', deadline_at=deadline.isoformat(), positions=positions, stopped={}, moved=[], moving=[],
        overlap_started_at=None, place=None, slots={}, confirmed=[], interests=[],
        earliest_slot=None, places=None, lit_places={}, matched_place_id=None,
        venue_origins=list(positions.values()), suppressed_places=[], reservation_order=None,
    )


def current_pair(people, pairs, actor):
    return pairs.get(people.get(actor, {}).get('pair_id'))


def close(pair, reason):
    identity = {key: pair[key] for key in ('id', 'people')}
    pair.clear()
    pair.update(identity, stage='closed', deadline_at=None, close_reason=reason)


def place_suppressed(pair, point, place_id=None):
    return any(
        (place_id is not None and place_id == place['id']) or distance(
            point, {'latitude': place['lat'], 'longitude': place['lon']},
        ) <= 30
        for place in pair.get('suppressed_places', ())
    )


def reserve_place(state, pair, place):
    state['reservation_order'] = state.get('reservation_order', 0) + 1
    pair.update(
        stage='time', place=place, overlap_started_at=None,
        reservation_order=state['reservation_order'],
    )


def update_earliest(pair, now):
    common = set.intersection(*(set(pair['slots'].get(member, [])) for member in pair['people']))
    earliest = min((value for value in common if datetime.fromisoformat(value) > now), default=None)
    if earliest != pair['earliest_slot']:
        pair.update(earliest_slot=earliest, confirmed=[])


def leave_lobby(people, actor):
    people[actor]['active'] = False


def advance(state, now, allowed, actor=None):
    people = state.setdefault('people', {})
    pairs = state.setdefault('pairs', {})
    state.setdefault('round_closes_at', boundary(now.replace(hour=0, minute=0, second=0, microsecond=0), now).isoformat())
    closes_at = datetime.fromisoformat(state['round_closes_at'])
    if now >= closes_at:
        deadline = closes_at + ROUND_LENGTH
        if now < deadline:
            mutual = lambda first, second: (second in people[first]['liked'] and first in people[second]['liked'] and allowed(first, second))
            for first, second in select_pairs(people, mutual, set()):
                pair_id = token_urlsafe(12)
                pair = {'id': pair_id, 'people': [first, second]}
                start_place(pair, people, deadline)
                pairs[pair_id] = pair
                people[first]['pair_id'] = people[second]['pair_id'] = pair_id
        for person in people.values():
            person['active'] = False
        state['round_closes_at'] = boundary(closes_at, now).isoformat()

    for pair in pairs.values():
        stage = pair['stage']
        if stage == 'closed' or (actor is not None and actor not in pair['people']):
            continue
        if not allowed(*pair['people']):
            close(pair, 'unavailable')
            continue
        if stage in {'place', 'time'} and now >= datetime.fromisoformat(pair['deadline_at']):
            close(pair, 'round_timeout')
        elif stage == 'place' and pair['overlap_started_at']:
            if now >= datetime.fromisoformat(pair['overlap_started_at']) + OVERLAP:
                first = min(pair['stopped'], key=pair['stopped'].get)
                place = pair['positions'][first]
                if place_suppressed(pair, place):
                    pair.update(overlap_started_at=None, stopped={})
                else:
                    reserve_place(state, pair, place)
                    update_earliest(pair, now)
        elif stage == 'time':
            update_earliest(pair, now)
        elif stage == 'confirmed':
            pair['stage'] = 'followup'


def act(state, actor, data, now, allowed, profile_card):
    action = data.get('action')
    people, pairs = state['people'], state['pairs']
    person = people.get(actor, {})
    pair = current_pair(people, pairs, actor)
    if action == 'block':
        if data.get('pair_id') is not None:
            if not pair or pair['stage'] == 'closed' or data['pair_id'] != pair['id']:
                raise DatingActionError('Pair unavailable.')
            target = next(member for member in pair['people'] if member != actor)
        else:
            target = target_for(people, data.get('person_id'))
            if (
                not person.get('active') or not target or target == actor or not allowed(actor, target)
                or data.get('round_closes_at') != state['round_closes_at']
            ):
                raise DatingActionError('Participant unavailable.')
        state.setdefault('blocks', {}).setdefault(actor, []).append(target)
        if pair and pair['stage'] != 'closed' and target in pair['people']:
            close(pair, 'unavailable')
        return
    if action in ('join', 'leave', 'like', 'unlike', 'open'):
        if data.get('round_closes_at') != state['round_closes_at']:
            raise DatingActionError('This round has ended. Refresh the lobby.')
        if action == 'join':
            if pair and pair['stage'] != 'closed':
                raise DatingActionError('Finish your current pair first.')
            previous = person if person.get('active') else {**participant(now), 'liked': person.get('liked', []), 'opened': person.get('opened', [])}
            people[actor] = {
                **previous,
                **profile_card,
                'point': point(data),
            }
            if pair and all(people[member].get('pair_id') != pair['id'] for member in pair['people']):
                del pairs[pair['id']]
            return
        if action == 'leave':
            if person:
                leave_lobby(people, actor)
            return
        target = target_for(people, data.get('person_id'))
        if not person.get('active') or not target or target == actor or not allowed(actor, target):
            raise DatingActionError('Participant unavailable.')
        if action == 'open':
            opened = person.setdefault('opened', [])
            if target not in opened:
                opened.append(target)
        if action == 'like' and target not in person['liked']:
            person['liked'].append(target)
        if action == 'unlike' and target in person['liked']:
            person['liked'].remove(target)
        return

    if not pair or pair['id'] != data.get('pair_id') or pair['stage'] == 'closed':
        raise DatingActionError('Pair unavailable.')
    stage = pair['stage']
    if action == 'cancel':
        if stage == 'followup':
            if data.get('confirm_disclosure') is not True:
                raise DatingActionError('Confirm sharing your profile before cancelling the meeting.')
        close(pair, 'participant_cancelled')
        if stage == 'followup':
            pair['cancelled_by'] = actor
    elif action == 'toggle_place' and stage == 'place':
        choice = next((place for place in pair.get('places') or () if place['id'] == data.get('place_id')), None)
        if choice is None:
            raise DatingActionError('Place unavailable.')
        own = pair['lit_places'].setdefault(actor, [])
        if choice['id'] in own:
            own.remove(choice['id'])
        else:
            own.append(choice['id'])
            other = next(member for member in pair['people'] if member != actor)
            if choice['id'] in pair['lit_places'].get(other, ()):
                pair['matched_place_id'] = choice['id']
                reserve_place(state, pair, {'latitude': choice['lat'], 'longitude': choice['lon']})
                update_earliest(pair, now)
    elif action in ('movement_started', 'position') and stage in {'place', 'time'} and not pair.get('places'):
        position = point(data) if action == 'position' else None
        if action == 'position':
            if actor not in pair['moving']:
                if position == pair['positions'][actor]:
                    return
                raise DatingActionError('Move your sign on the map first.')
            pair['moving'].remove(actor)
            if position == pair['positions'][actor] and actor not in pair['moved']:
                return
        elif actor not in pair['moving']:
            pair['moving'].append(actor)
        pair.update(stage='place', place=None, confirmed=[], overlap_started_at=None, reservation_order=None)
        pair['stopped'].pop(actor, None)
        if position:
            pair['positions'][actor] = position
            if actor not in pair['moved']:
                pair['moved'].append(actor)
            pair['stopped'][actor] = now.isoformat()
            if len(pair['stopped']) == 2 and distance(*pair['positions'].values()) <= 30:
                first = min(pair['stopped'], key=pair['stopped'].get)
                if not place_suppressed(pair, pair['positions'][first]):
                    pair['overlap_started_at'] = now.isoformat()
    elif action == 'select_slots' and stage == 'time':
        slots = data.get('slots')
        available = next_slots(now)
        if not isinstance(slots, list) or len(slots) > len(available) or any(slot not in available for slot in slots):
            raise DatingActionError('Time unavailable.')
        pair['slots'][actor] = sorted(set(slots))
        update_earliest(pair, now)
    elif action == 'confirm' and stage == 'time':
        if not pair['earliest_slot'] or data.get('slot') != pair['earliest_slot'] or data.get('place') != pair['place']:
            raise DatingActionError('The selected place or time has changed.')
        if actor not in pair['confirmed']:
            pair['confirmed'].append(actor)
        if len(pair['confirmed']) == 2:
            pair.update(stage='followup', deadline_at=None)
    elif action == 'answer' and stage == 'followup' and type(data.get('yes')) is bool:
        if not data['yes']:
            close(pair, 'followup_declined')
        else:
            if actor not in pair['interests']:
                pair['interests'].append(actor)
            if len(pair['interests']) == 2:
                del pairs[pair['id']]
                pair['id'] = token_urlsafe(12)
                pairs[pair['id']] = pair
                for member in pair['people']:
                    people[member]['pair_id'] = pair['id']
                start_place(pair, people, now + ROUND_LENGTH)
    else:
        raise DatingActionError('Action unavailable at this stage.')


def view(state, actor, now, allowed):
    people, pairs = state['people'], state['pairs']
    person = people.get(actor, {})
    visible = [
        (key, item) for key, item in people.items()
        if item['active'] and key != actor and allowed(actor, key)
    ]
    cards = [
        {'person_id': item['lobby_id'], 'gender': item['gender'], 'pseudonym': item['pseudonym'],
         'age': item['age'], **item['point'], 'liked': key in person['liked'],
         'opened': key in person.get('opened', [])}
        for key, item in visible
    ] if person.get('active') else []
    pair = current_pair(people, pairs, actor)
    pair_view = None
    if pair:
        pair_view = {key: pair[key] for key in ('id', 'stage', 'deadline_at')}
        if pair['stage'] == 'closed':
            pair_view['close_reason'] = pair['close_reason']
        else:
            other = next(member for member in pair['people'] if member != actor)
            my_slots = pair['slots'].get(actor, [])
            available = next_slots(now)
            pair_view.update(
                my_symbol='yin' if actor == pair['people'][0] else 'yang',
                my_position=pair['positions'][actor], other_position=pair['positions'][other],
                overlap_started_at=pair['overlap_started_at'],
                overlap_place=pair['positions'][min(pair['stopped'], key=pair['stopped'].get)]
                if pair['stopped'] else None,
                place=pair['place'], earliest_slot=pair['earliest_slot'],
                available_slots=available, my_slots=my_slots,
                other_slots=pair['slots'].get(other, []),
                common_slots=sorted(set(my_slots).intersection(pair['slots'].get(other, []), available)),
                my_confirmed=actor in pair['confirmed'],
                my_showed_interest=actor in pair['interests'],
                places=pair.get('places') or [],
                lit_place_ids=pair.get('lit_places', {}).get(actor, []),
                matched_place_id=pair.get('matched_place_id'),
            )
    return {
        'round_closes_at': state['round_closes_at'], 'joined': bool(person.get('active')),
        'participants': cards, 'participant_count': len(visible),
        'game_point': person.get('point'), 'pair': pair_view,
        'profile': {key: person.get(key) for key in ('age', 'gender', 'pseudonym')},
    }
