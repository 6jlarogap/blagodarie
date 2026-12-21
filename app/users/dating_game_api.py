from collections.abc import Mapping
from copy import deepcopy
from datetime import timezone as datetime_timezone
from functools import lru_cache
import logging
import re

from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from . import dating_game
from .dating import DatingAPI, actor_profile, settings_for
from .dating_access import people_allow_each_other
from .dating_clock import aware_time
from .dating_invites import mark_invite_joined
from .dating_live import notify_dating
from .dating_round import DatingActionError
from .models import DatingGame, Oauth, Profile, TelegramApiMixin


logger = logging.getLogger(__name__)


def notify_first_entry(inviter):
    try:
        sent = TelegramApiMixin().send_to_telegram(
            'По вашей ссылке новый участник впервые вошёл в лобби знакомств.', user=inviter,
        )
    except Exception:
        sent = False
    if not sent:
        logger.warning('First lobby entry notification could not be delivered')


def profile_point(profile):
    if profile is not None and profile.latitude is not None and profile.longitude is not None:
        return {'latitude': float(profile.latitude), 'longitude': float(profile.longitude)}
    return None


def access(state, user):
    ids = {key for key, person in state.get('people', {}).items() if person['active']}
    actor = str(user.pk) if user else None
    for pair in state.get('pairs', {}).values():
        if pair['stage'] != 'closed' and (actor is None or actor in pair['people']):
            ids.update(pair['people'])
    users = {
        str(item.pk): item for item in get_user_model().objects.filter(pk__in=ids, is_active=True).select_related('profile')
        if getattr(item, 'profile', None) and item.profile.owner_id is None
    }
    # Refresh the lobby before advancing a round, including in the background worker.
    people = state.get('people', {})
    for key, person in people.items():
        if not person['active']:
            continue
        point = profile_point(users[key].profile if key in users else None)
        person['point'] = point
        if point is None:
            dating_game.leave_lobby(people, key)
    if user:
        users[str(user.pk)] = user

    @lru_cache(maxsize=None)
    def reciprocal(first, second):
        return first in users and second in users and people_allow_each_other(users[first], users[second])

    def allowed(first, second):
        blocks = state.get('blocks', {})
        return second not in blocks.get(first, ()) and first not in blocks.get(second, ()) and reciprocal(*sorted((first, second)))

    return allowed


def completed_years(birthday, today):
    before_birthday = (today.month, today.day) < (birthday.month, birthday.day)
    return today.year - birthday.year - before_birthday


def demographics(profile, today):
    dob = profile.dob
    age = completed_years(dob.d, today) if dob and not (dob.no_month or dob.no_day) else None
    gender = {'f': 'female', 'm': 'male'}.get(profile.gender)
    return {'age': age, 'gender': gender}


def profile_card(profile, settings, previous, data, today):
    from app.models import UnclearDate

    card = demographics(profile, today)
    changes = {}
    if card['gender'] is None:
        gender = data.get('gender')
        if gender not in ('female', 'male'):
            raise DatingActionError('Choose a gender.')
        card['gender'] = gender
        changes['gender'] = 'f' if gender == 'female' else 'm'
    if card['age'] is None:
        value = data.get('dob')
        if not isinstance(value, str) or len(value) != 10 or UnclearDate.check_safe_str(value, format='ymd'):
            raise DatingActionError('Enter your full date of birth.')
        dob = UnclearDate.from_str_safe(value, format='ymd')
        if dob.no_month or dob.no_day or dob > today:
            raise DatingActionError('Enter a valid date of birth.')
        if profile.dob and not value.startswith(profile.dob.str_safe(format='ymd') + '-'):
            raise DatingActionError('Complete the date of birth in your profile.')
        card['age'] = completed_years(dob.d, today)
        changes['dob'] = dob
    if not 1 <= card['age'] <= 120:
        raise DatingActionError('Your age must be from 1 to 120.')
    pseudonym = data.get('pseudonym', previous.get('pseudonym', settings['pseudonym'])) or ''
    if not isinstance(pseudonym, str) or len(pseudonym) > 40:
        raise DatingActionError('Enter up to 40 characters for the display name.')
    card['pseudonym'] = pseudonym.strip()
    return card, changes


def prefetch_venues(profile, actor, data):
    from datetime import datetime
    from math import floor

    point = profile_point(profile)
    if point is None:
        return []
    state = DatingGame.objects.filter(pk=1).values_list('state', flat=True).first() or {}
    pair = dating_game.current_pair(state.get('people', {}), state.get('pairs', {}), actor)
    now = aware_time(timezone.now())
    if pair:
        needs_places = (
            pair['stage'] == 'place' and 'places' in pair and pair['places'] is None
            and now < datetime.fromisoformat(pair['deadline_at'])
        )
        needs_places = needs_places or (
            pair['stage'] in {'confirmed', 'followup'} and data is not None
            and data.get('action') == 'answer' and data.get('yes') is True
            and data.get('pair_id') == pair['id'] and bool(pair['interests'])
        )
    else:
        closes_at = state.get('round_closes_at')
        person = state.get('people', {}).get(actor, {})
        needs_places = bool(
            closes_at and person.get('active') and person.get('liked')
            and datetime.fromisoformat(closes_at) <= now
            < datetime.fromisoformat(closes_at) + dating_game.ROUND_LENGTH
        )
    if not needs_places:
        return []
    return osm_venues(floor(point['latitude'] * 50), floor(point['longitude'] * 50))


def osm_venues(lat_cell, lon_cell):
    from http.client import HTTPException
    import json
    from urllib.parse import urlencode
    from urllib.request import urlopen

    from django.core.cache import cache

    cache_key = f'dating-venues-v2:{lat_cell}:{lon_cell}'
    cached = cache.get(cache_key)
    if cached is not None:
        return cached
    latitude = min(89.99, (lat_cell + 0.5) / 50)
    longitude = min(179.99, (lon_cell + 0.5) / 50)
    # Allow for the coarse cell and randomized sign offset beyond the 3 km venue radius.
    area = f'around:5100,{latitude:.2f},{longitude:.2f}'
    halls = (
        '["amenity"~"^(events_venue|community_centre|arts_centre|conference_centre|theatre)$"]',
        '["leisure"="dance"]', '["shop"="massage"]', '["tourism"="museum"]',
    )
    public = '["name"]["access"!~"^(no|private)$"]'
    query = (
        f'[out:json][timeout:3];nwr{public}["amenity"="cafe"]({area});out center qt 100;('
        + ''.join(f'nwr{public}{tags}({area});' for tags in halls)
        + ');out center qt 100;'
    )
    url = 'https://maps.mail.ru/osm/tools/overpass/api/interpreter?' + urlencode({'data': query})
    try:
        with urlopen(url, timeout=2) as response:
            payload = json.loads(response.read(512 * 1024))
        elements = payload.get('elements') if isinstance(payload, dict) else None
    except (OSError, HTTPException, ValueError):
        elements = None
    places = []
    if isinstance(elements, list):
        for element in elements[:200]:
            if not isinstance(element, dict) or element.get('type') not in ('node', 'way', 'relation'):
                continue
            if type(element.get('id')) is not int:
                continue
            tags, center = element.get('tags'), element.get('center', element)
            if not isinstance(tags, dict) or not isinstance(center, dict):
                continue
            title = tags.get('name')
            if not isinstance(title, str) or not title.strip() or tags.get('access') in ('no', 'private'):
                continue
            lat, lon = center.get('lat'), center.get('lon')
            try:
                dating_game.point({'latitude': lat, 'longitude': lon})
            except DatingActionError:
                continue
            places.append({
                'id': f'osm:{element["type"]}:{element["id"]}', 'title': title.strip()[:255],
                'lat': lat, 'lon': lon, 'kind': 'osm',
            })
    cache.set(cache_key, places, 900 if elements is not None else 60)
    return places


def restricted_people(state, pair, users):
    from django.db.models import Q

    from .meetups import MeetupsAPI
    from .models import MeetupPersonMark

    members = {user.pk for user in users}
    visibility = MeetupsAPI()
    restricted = {pk for user in users for pk in visibility.rental_mistrust_owner_ids(user)}
    marks = MeetupPersonMark.objects.filter(excluded=True).filter(Q(user_id__in=members) | Q(target_id__in=members))
    for first, second in marks.values_list('user_id', 'target_id'):
        restricted.update((first, second))
    for actor, targets in state.get('blocks', {}).items():
        if actor in pair['people']:
            restricted.update(map(int, targets))
        elif any(member in targets for member in pair['people']):
            restricted.add(int(actor))
    return restricted - members


def earlier_reservations(state, pair, restricted, now):
    from datetime import datetime

    for other in state['pairs'].values():
        if other is pair or not other.get('place') or not restricted.intersection(map(int, other['people'])):
            continue
        order = pair.get('reservation_order')
        if order is not None and (other.get('reservation_order') or 0) >= order:
            continue
        if other['stage'] == 'time':
            expires = other['deadline_at']
        elif other['stage'] in {'confirmed', 'followup'}:
            expires = other.get('earliest_slot')
        else:
            continue
        if expires and datetime.fromisoformat(expires) > now:
            point = other['place']
            yield {
                'id': other.get('matched_place_id'), 'lat': point['latitude'], 'lon': point['longitude'],
            }


def refresh_places(pair, state, osm, now):
    from datetime import datetime

    from .dating_access import public_events, visible_events
    from .models import MeetupAssignment

    if not pair or pair['stage'] == 'closed' or 'places' not in pair:
        return
    if pair['deadline_at'] and now >= datetime.fromisoformat(pair['deadline_at']):
        return
    previous = pair['places']
    if previous is None and pair['stage'] != 'place':
        return
    users = get_user_model().objects.in_bulk(pair['people'])
    if len(users) != 2:
        return
    first, second = users.values()
    restricted = restricted_people(state, pair, (first, second))
    origins = pair['venue_origins']
    latitudes = [point['latitude'] for point in origins]
    scoped = public_events().filter(
        latitude__gte=max(-90, max(latitudes) - 0.03), latitude__lte=min(90, min(latitudes) + 0.03),
        longitude__range=(-180, 180),
    )
    events = {
        event.pk: {
            'id': f'event:{event.public_id}', 'title': event.title or event.address,
            'lat': event.latitude, 'lon': event.longitude, 'kind': 'event',
        }
        for event in scoped.iterator()
        if max(dating_game.distance(
            {'latitude': event.latitude, 'longitude': event.longitude}, point,
        ) for point in origins) <= 3000
    }
    visible_ids = set(visible_events(first).filter(pk__in=events).filter(
        pk__in=visible_events(second).values('pk'),
    ).values_list('pk', flat=True)) if events else set()
    assigned = set(MeetupAssignment.objects.filter(
        event_id__in=events, user_id__in=restricted, user__is_active=True,
    ).values_list('event_id', flat=True)) if events and restricted else set()
    blocked_ids = set(events) - visible_ids | assigned | set(
        scoped.filter(pk__in=events, owner_id__in=restricted).values_list('pk', flat=True),
    )
    suppressed = pair.setdefault('suppressed_places', [])
    for blocked in [
        *(events[pk] for pk in sorted(blocked_ids)),
        *earlier_reservations(state, pair, restricted, now),
    ]:
        if blocked not in suppressed:
            suppressed.append(blocked)

    if previous is None:
        nearby = []
        for place in {p['id']: p for p in [*events.values(), *osm]}.values():
            point = {'latitude': place['lat'], 'longitude': place['lon']}
            distance = max(dating_game.distance(point, origin) for origin in origins)
            if distance <= 3000:
                nearby.append((distance, place['id'], place))
        previous = [place for _, _, place in sorted(nearby)]
    current_events = {place['id']: place for place in events.values()}
    remaining = []
    for place in previous:
        if place['kind'] == 'event' and current_events.get(place['id']) != place:
            if place not in suppressed:
                suppressed.append(place)
            continue
        remaining.append(place)
    remaining = [place for place in remaining if not dating_game.place_suppressed(
        pair, {'latitude': place['lat'], 'longitude': place['lon']}, place['id'],
    )][:24]
    pair['places'] = remaining
    if pair['place'] and dating_game.place_suppressed(pair, pair['place'], pair.get('matched_place_id')):
        dating_game.close(pair, 'unavailable')
        return
    ids = {place['id'] for place in remaining}
    for member, choices in pair['lit_places'].items():
        pair['lit_places'][member] = [choice for choice in choices if choice in ids]


def add_private_place_hints(pair_view, user):
    from .models import MeetupPlaceMark

    places = pair_view.get('places', []) if pair_view else []
    event_ids = [place['id'][6:] for place in places if place['kind'] == 'event']
    if not event_ids:
        return
    liked = set(MeetupPlaceMark.objects.filter(
        user=user, event__public_id__in=event_ids, liked=True,
    ).values_list('event__public_id', flat=True))
    pair_view['places'] = [
        dict(place, liked=place['id'][6:] in liked) if place['kind'] == 'event' else place
        for place in places
    ]


def save_game(game, previous, notify=True):
    if game.state == previous:
        return False
    game.save(update_fields=['state'])
    if notify:
        transaction.on_commit(notify_dating)
    return True


@transaction.atomic
def advance_game():
    game = DatingGame.objects.select_for_update().filter(pk=1).first()
    if not game:
        return False
    previous = deepcopy(game.state)
    now = aware_time(timezone.now()).astimezone(datetime_timezone.utc)
    allowed = access(game.state, None)
    for pair in game.state.get('pairs', {}).values():
        if pair.get('overlap_started_at') and allowed(*pair['people']):
            refresh_places(pair, game.state, [], now)
    dating_game.advance(game.state, now, allowed)
    return save_game(game, previous)


class DatingGameAPI(DatingAPI):
    def get(self, request):
        return self.run(request)

    def post(self, request):
        if not isinstance(request.data, Mapping):
            raise ValidationError({'detail': 'Expected an object.'})
        return self.run(request, request.data)

    def run(self, request, data=None):
        profile = actor_profile(request)
        actor = str(request.user.pk)
        osm = prefetch_venues(profile, actor, data)
        error = None
        with transaction.atomic():
            game, _ = DatingGame.objects.select_for_update().get_or_create(pk=1)
            profile = Profile.objects.select_for_update().get(pk=profile.pk)
            settings = settings_for(profile)
            now = aware_time(timezone.now()).astimezone(datetime_timezone.utc)
            today = now.date()
            state = game.state
            previous = deepcopy(state)
            allowed = access(state, request.user)
            pair_before = dating_game.current_pair(state.get('people', {}), state.get('pairs', {}), actor)
            if pair_before and pair_before['stage'] != 'closed' and allowed(*pair_before['people']):
                refresh_places(pair_before, state, osm, now)
            dating_game.advance(state, now, allowed, actor)
            pair = dating_game.current_pair(state['people'], state['pairs'], actor)
            if pair is not pair_before:
                refresh_places(pair, state, osm, now)
            notify = state != previous
            if data is not None:
                try:
                    card = None
                    action = data.get('action')
                    if action == 'join':
                        card, changes = profile_card(profile, settings, state['people'].get(actor, {}), data, today)
                    first_entry = card is not None and actor not in state['people']
                    dating_game.act(state, actor, data, now, allowed, card)
                    if card is not None:
                        if changes:
                            for field, value in changes.items():
                                setattr(profile, field, value)
                            update_fields = list(changes)
                            if 'dob' in changes:
                                update_fields.extend(('dob_no_month', 'dob_no_day'))
                            profile.save(update_fields=update_fields)
                        location = state['people'][actor]['point']
                        if profile.put_geodata(**location):
                            from .group_map_events import publish_map_changed
                            transaction.on_commit(lambda: publish_map_changed(request.user.pk), robust=True)
                        inviter = mark_invite_joined(profile, None, now) if first_entry else None
                        if inviter:
                            transaction.on_commit(lambda: notify_first_entry(inviter), robust=True)
                    if action == 'answer' and data.get('yes') is True:
                        pair = dating_game.current_pair(state['people'], state['pairs'], actor)
                        if pair['stage'] == 'place':
                            refresh_places(pair, state, osm, now)
                            notify = True
                    elif action == 'toggle_place':
                        notify = notify or pair['stage'] == 'time'
                    elif action not in ('open', 'like', 'unlike'):
                        notify = True
                except DatingActionError as failure:
                    error = failure
            save_game(game, previous, notify)
            result = dating_game.view(state, actor, now, allowed)
            add_private_place_hints(result['pair'], request.user)
            visible = {card['person_id']: card for card in result['participants']}
            for card in visible.values():
                card.update(age=None, gender=None, dob=None)
            visible_users = {key: person['lobby_id'] for key, person in state['people'].items()
                             if person['lobby_id'] in visible}
            profiles = Profile.objects.filter(user_id__in=visible_users).select_related('user')
            telegram_names = dict(Oauth.objects.filter(
                user_id__in=visible_users, provider=Oauth.PROVIDER_TELEGRAM,
            ).values_list('user_id', 'username'))
            for source in profiles:
                card = visible[visible_users[str(source.user_id)]]
                card.update(demographics(source, today))
                if card['age'] is not None:
                    card['dob'] = source.dob.str_safe(format='ymd')
                card['profile_uuid'] = str(source.uuid)
                username = telegram_names.get(source.user_id) or ''
                card['telegram_profile_url'] = f'https://t.me/{username}' if re.fullmatch(r'[A-Za-z0-9_]+', username) else None
                card['bot_profile_url'] = TelegramApiMixin().get_deeplink(source.user) or None
            result['game_point'] = profile_point(profile)
            if result['pair'] and result['pair']['stage'] == 'closed':
                pair = state['pairs'][result['pair']['id']]
                cancelled_by = pair.get('cancelled_by')
                if cancelled_by and cancelled_by != actor and actor in pair['people']:
                    source = Profile.objects.filter(user_id=cancelled_by, user__is_active=True).select_related('user').first()
                    if source and people_allow_each_other(request.user, source.user):
                        result['pair']['cancelled_by'] = str(source.uuid)
                        result['pair']['cancelled_profile_url'] = TelegramApiMixin().get_deeplink(source.user) or None
            result['profile'].update(demographics(profile, today))
            result['profile']['dob'] = profile.dob.str_safe(format='ymd') if profile.dob else None
            if result['profile']['pseudonym'] is None:
                result['profile']['pseudonym'] = settings['pseudonym']
        if error:
            raise ValidationError({'detail': str(error)}) from error
        return Response(result)
