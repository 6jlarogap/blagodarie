from datetime import datetime

from .dating_round import (
    DatingActionError, advance, boundary,
    pair_action, participant, venue_times,
)
from .dating_settings import complete


ACTIVE_STAGES = {'offered', 'choosing', 'choosing_time', 'awaiting_owner', 'confirmed'}


def get_pair(state, actor):
    return max(
        (pair for pair in state.get('pairs', {}).values() if actor in pair['people']),
        key=lambda pair: pair['created_at'], default=None,
    )


def can_join(lobby, actor, settings):
    pair = get_pair(lobby.state, actor)
    return complete(settings) and (not pair or pair['stage'] not in ACTIVE_STAGES)


def advance_evening(lobby, starts_at, now, allowed, match_allowed, priorities):
    state = lobby.state
    stored = state.get('closes_at')
    closes_at = datetime.fromisoformat(stored) if stored else boundary(starts_at, now)
    advance(state, now, closes_at, allowed, match_allowed, priorities)
    if now >= closes_at:
        closes_at = boundary(starts_at, now)
    state['closes_at'] = closes_at.isoformat()


def time_options(evening, now):
    if evening.enabled:
        return list(venue_times(evening.starts_at, evening.ends_at, now))
    return []


def act(lobby, actor, action, data, now, *, event_id, is_owner, allowed, settings, venues):
    state = lobby.state
    people = state['people']
    person = people.get(actor)
    if action in ('join', 'leave', 'open', 'like', 'unlike') and data.get('round_closes_at') != state['closes_at']:
        raise DatingActionError('This round has ended. Refresh the lobby.')
    if action == 'join':
        if not can_join(lobby, actor, settings):
            raise DatingActionError('Dating entry is unavailable.')
        if person and person['active']:
            if event_id not in person['entry_events']:
                person['entry_events'].append(event_id)
            return
        people[actor] = {**participant(now), **{
            key: person[key] for key in ('opened', 'liked', 'lobby_id', 'entry_events')
        }} if person else participant(now)
        if event_id not in people[actor]['entry_events']:
            people[actor]['entry_events'].append(event_id)
        people[actor]['expanded'] = settings['expanded']
        return
    if action == 'leave':
        if person:
            person['active'] = False
        return
    if action in ('open', 'like', 'unlike'):
        lobby_id = data.get('person_id')
        target = next((key for key, info in people.items() if info['lobby_id'] == lobby_id), None)
        if not target or not person or not person['active'] or target == actor:
            raise DatingActionError('Participant unavailable.')
        if target not in people or not people[target]['active'] or not allowed(actor, target):
            raise DatingActionError('Participant unavailable.')
        if target not in person['opened']:
            person['opened'].append(target)
        if action == 'like' and target not in person['liked']:
            person['liked'].append(target)
        if action == 'unlike' and target in person['liked']:
            person['liked'].remove(target)
        return

    if action in ('owner_confirm', 'owner_decline'):
        pair_id = data.get('pair_id')
        pair = state['pairs'].get(pair_id) if is_owner and isinstance(pair_id, str) else None
        if pair and pair.get('venue_id') != event_id:
            pair = None
    else:
        pair = get_pair(state, actor)
        if pair and data.get('pair_id') != pair['id']:
            pair = None
    if not pair or pair['stage'] not in ACTIVE_STAGES:
        raise DatingActionError('Pair unavailable.')
    venue_id = data.get('venue_id')
    if action == 'vote':
        eligible_times = venues.get(venue_id) if isinstance(venue_id, str) else None
        if not eligible_times:
            raise DatingActionError('Venue or time unavailable.')
        if pair['stage'] == 'choosing_time' and (
            venue_id != pair['venue_id'] or data.get('time') not in eligible_times
        ):
            raise DatingActionError('Venue or time unavailable.')
    pair_action(
        state, pair, actor, action, now, is_owner=is_owner,
        venue_id=venue_id, time=data.get('time'),
    )
