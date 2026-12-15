from datetime import datetime, time, timedelta
from functools import lru_cache
from logging import getLogger
from urllib.parse import urlencode

from django.conf import settings
from django.core.exceptions import ObjectDoesNotExist
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from django.utils.crypto import constant_time_compare
from django.utils.dateparse import parse_datetime
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from contact.models import CurrentState

from .dating_access import people_allow_each_other, visible_events
from .dating_clock import aware_time, database_time, local_date
from .dating_invites import get_invite, invitation_preview, mark_invite_joined, revoke_invite
from .dating_round import MEETING_LENGTH, DatingActionError, compatible, transition
from .dating_session import ACTIVE_STAGES, act, advance_evening, can_join, get_pair, time_options
from .dating_settings import DEFAULT_SETTINGS, complete, distance_km, update_settings
from .models import DatingEvening, DatingLobby, DatingProfile, MeetupEvent, MeetupPlaceMark, Oauth, TelegramApiMixin


logger = getLogger(__name__)


class DatingAPI(APIView):
    permission_classes = [IsAuthenticated]


def actor_profile(request):
    return profile_for_user(request.user)


def profile_for_user(user):
    try:
        profile = user.profile
    except ObjectDoesNotExist as error:
        raise PermissionDenied() from error
    if not user.is_active or profile.owner_id is not None:
        raise PermissionDenied()
    return profile


def settings_for(profile):
    stored = DatingProfile.objects.filter(profile=profile).first()
    return {**DEFAULT_SETTINGS, **(stored.settings if stored else {})}


def departure(value):
    if value.get('departure_latitude') is not None:
        return value['departure_latitude'], value['departure_longitude']


def settings_response(value):
    return {
        **value,
        'complete': complete(value) and bool(departure(value)) and bool(value['availability']),
        'has_default_point': False,
    }


class DatingSettingsAPI(DatingAPI):
    def get(self, request):
        profile = actor_profile(request)
        return Response(settings_response(settings_for(profile)))

    @transaction.atomic
    def patch(self, request):
        profile = actor_profile(request)
        stored, _ = DatingProfile.objects.select_for_update().get_or_create(profile=profile)
        try:
            value = update_settings(stored.settings, request.data)
        except DatingActionError as error:
            raise ValidationError({'detail': str(error)}) from error
        stored.settings = value
        stored.save(update_fields=['settings'])
        return Response(settings_response(value))


class DatingBotInviteAPI(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]

    def post(self, request):
        token = request.data.get('tg_token')
        configured_token = settings.TELEGRAM_BOT_TOKEN
        if not configured_token or not isinstance(token, str) or not constant_time_compare(token, configured_token):
            raise PermissionDenied()
        uid = request.data.get('tg_uid')
        if type(uid) not in (int, str) or not str(uid).isascii() or not str(uid).isdecimal():
            raise PermissionDenied()
        identity = Oauth.objects.select_related('user__profile').filter(
            provider=Oauth.PROVIDER_TELEGRAM, uid=str(uid),
        ).first()
        if identity is None:
            raise PermissionDenied()
        return Response(get_invite(profile_for_user(identity.user), None, current_lobby=True))


class DatingInviteAPI(DatingAPI):
    def post(self, request):
        return Response(get_invite(actor_profile(request), request.data.get('date'),
                                   current_lobby=request.data.get('current_lobby') is True))

    def delete(self, request):
        revoke_invite(actor_profile(request), request.query_params.get('date'),
                      current_lobby=request.query_params.get('current_lobby') == '1')
        return Response(status=204)


class DatingInvitePreviewAPI(DatingAPI):
    def get(self, request, start_param):
        return Response(invitation_preview(actor_profile(request), start_param, accept=False))

    def post(self, request, start_param):
        return Response(invitation_preview(actor_profile(request), start_param, accept=True))


def person_summary(person, *, lobby_id=None, row=None, trusted_users=()):
    data = person.settings
    return {
        'id': lobby_id, 'pseudonym': data['pseudonym'], 'age': data['age'],
        'portrait': person.profile.photo.url if data.get('show_portrait') and person.profile.photo else None,
        'trusted': bool(data.get('show_trust') and person.profile.user_id in trusted_users),
        'opened': bool(row and str(person.profile.uuid) in row['opened']),
        'liked': bool(row and str(person.profile.uuid) in row['liked']),
    }


def event_summary(event, evening, owner, lobby=None):
    return {
        'id': str(event.public_id), 'title': event.title, 'address': event.address,
        'is_owner': owner, 'enabled': bool(evening and evening.enabled),
        'starts_at': aware_time(evening.starts_at).isoformat() if evening else None,
        'ends_at': aware_time(evening.ends_at).isoformat() if evening else None,
        'closes_at': lobby.state.get('closes_at') if lobby else None,
        'price': evening.price if evening else '',
        'entry_terms': evening.entry_terms if evening else '',
        'landmark': evening.landmark if evening else '',
    }


def pair_summary(pair, partner=None, actor=None):
    if not pair:
        return None
    vote = pair['votes'].get(actor)
    return {
        'id': pair['id'], 'stage': pair['stage'], 'partner': partner,
        'venue_id': pair.get('venue_id'), 'time': pair.get('time'),
        'venue': pair.get('venue'),
        'deadline': pair['deadline'], 'code': pair.get('code'),
        'cancel_reason': pair.get('cancel_reason'),
        'accepted': actor in pair['accepted'],
        'selection': {'venue_id': vote[0], 'time': vote[1]} if vote else None,
    }


def snapshot(event, evening, profile, people, allowed, owner, evenings, lobby, venues, entry_venues, now):
    summary = event_summary(event, evening, owner, lobby)
    empty = {
        'event': summary, 'joined': False, 'can_join': False, 'admission_open': False, 'people': [], 'pair': None,
        'owner_requests': [], 'venue_options': [], 'time_options': [], 'own_departure': None,
    }
    if not lobby:
        return empty
    actor = str(profile.uuid)
    state = lobby.state
    row = state['people'].get(actor)
    joined = bool(row and row['active'])
    pair = get_pair(state, actor)
    partner = None
    if pair and pair['stage'] in {'choosing', 'choosing_time', 'awaiting_owner', 'confirmed'}:
        other = next(person_id for person_id in pair['people'] if person_id != actor)
        if other in people:
            partner = person_summary(people[other])
    if pair and pair['stage'] == 'finished':
        pair = None
    available = venues if pair and pair['stage'] in {'choosing', 'choosing_time'} else entry_venues
    visible_ids = set(visible_events(profile.user).values_list('pk', flat=True))
    open_admission = any(
        venue.starts_at <= now and time_options(venue, now) and local_date(venue.starts_at) == lobby.date
        for venue in evenings.values() if venue.event_id in visible_ids
    )
    trusted_users = set(CurrentState.objects.filter(
        user_from_id=profile.user_id, attitude=CurrentState.TRUST, is_reverse=False,
    ).values_list('user_to_id', flat=True)) if joined else set()
    options = [venue_summary(key, evenings[key]) for key in available]
    own_departure = None
    if pair and pair['stage'] in {'choosing', 'choosing_time'}:
        point = departure(people[actor].settings) if actor in people else None
        if point:
            own_departure = {'latitude': point[0], 'longitude': point[1]}
        partner_id = next(person_id for person_id in pair['people'] if person_id != actor)
        if partner_id in people:
            participant_marks = set(MeetupPlaceMark.objects.filter(
                user_id__in=(profile.user_id, people[partner_id].profile.user_id), liked=True,
                event_id__in=[evenings[key].event_id for key in available],
            ).values_list('user_id', 'event_id'))
            for option in options:
                event_pk = evenings[option['id']].event_id
                selection = pair.get('venue_id')
                option.update(
                    own_favorite=(profile.user_id, event_pk) in participant_marks,
                    partner_favorite=(people[partner_id].profile.user_id, event_pk) in participant_marks,
                    own_selected=option['id'] == (selection or pair['votes'].get(actor, [None])[0]),
                    partner_selected=option['id'] == (selection or pair['votes'].get(partner_id, [None])[0]),
                )
    return {
        **empty,
        'joined': joined,
        'can_join': bool(entry_venues) and can_join(lobby, actor, settings_for(profile)),
        'admission_open': open_admission,
        'people': [person_summary(people[other], row=row, lobby_id=info['lobby_id'], trusted_users=trusted_users)
                   for other, info in state['people'].items()
                   if joined and info['active'] and other != actor and allowed(actor, other)],
        'pair': pair_summary(pair, partner, actor),
        'owner_requests': [pair_summary(item) for item in state['pairs'].values()
                           if owner and item.get('venue_id') == summary['id']
                           and item['stage'] in {'awaiting_owner', 'confirmed'}],
        'venue_options': options,
        'own_departure': own_departure,
        'time_options': venues.get(pair.get('venue_id'), []) if pair else [],
    }


def venue_summary(key, venue):
    return {
        'id': key, 'title': venue.event.title, 'address': venue.event.address,
        'latitude': venue.event.latitude, 'longitude': venue.event.longitude,
        'price': venue.price, 'entry_terms': venue.entry_terms, 'landmark': venue.landmark,
    }


def configure(evening, event, data, now):
    starts_at = data.get('starts_at')
    ends_at = data.get('ends_at')
    try:
        starts_at = parse_datetime(starts_at) if isinstance(starts_at, str) else None
        ends_at = parse_datetime(ends_at) if isinstance(ends_at, str) else None
    except ValueError:
        starts_at = ends_at = None
    if not starts_at or not ends_at or timezone.is_naive(starts_at) or timezone.is_naive(ends_at):
        raise DatingActionError('Provide a start and end with a time zone.')
    if not MEETING_LENGTH <= ends_at - starts_at <= timedelta(days=1) or ends_at <= now:
        raise DatingActionError('Provide an upcoming venue interval between 30 minutes and 24 hours.')
    if not isinstance(data.get('enabled'), bool):
        raise DatingActionError('Invalid venue availability.')
    values = {}
    for field, limit in (('price', 100), ('entry_terms', 300), ('landmark', 300)):
        value = data.get(field, '')
        if not isinstance(value, str) or len(value) > limit:
            raise DatingActionError(f'Invalid {field}.')
        values[field] = value.strip()
    if evening and evening.starts_at <= now < evening.ends_at:
        if starts_at != evening.starts_at or ends_at != evening.ends_at:
            raise DatingActionError('The interval cannot change after the evening has started.')
    if evening is None:
        evening = DatingEvening(event=event)
    evening.starts_at = database_time(starts_at)
    evening.ends_at = database_time(ends_at)
    evening.enabled = data['enabled']
    for field, value in values.items():
        setattr(evening, field, value)
    evening.save()
    evening.starts_at = starts_at
    evening.ends_at = ends_at
    return evening


def load_people(lobby, actor=None):
    relevant = Q(profile__uuid__in=lobby.state.get('people', {}))
    if actor is not None:
        relevant |= Q(profile=actor)
    return {
        str(person.profile.uuid): person
        for person in DatingProfile.objects.select_related('profile__user').filter(
            relevant, profile__owner__isnull=True, profile__user__is_active=True,
        )
    }


def compatible_profiles(people, first, second):
    first_person, second_person = people.get(first), people.get(second)
    if not first_person or not second_person:
        return False
    if not (complete(first_person.settings) and complete(second_person.settings)
            and compatible(first_person.settings, second_person.settings)):
        return False
    return people_allow_each_other(first_person.profile.user, second_person.profile.user)


def notify_after_commit(lobby, previous, people, evenings):
    messages = {
        'offered': 'Пара найдена. Откройте «Знакомства», чтобы выбрать ресторан и время.',
        'confirmed': 'Столик подтверждён. Адрес, время и код встречи доступны в «Знакомствах».',
        'cancelled': 'Встреча отменена. Откройте «Знакомства», чтобы войти снова.',
        'round_closed': 'Раунд завершён. Откройте «Знакомства», чтобы войти снова.',
    }
    notifications = []
    for entry in lobby.state.get('history', [])[previous:]:
        stage = entry['stage']
        pair = lobby.state['pairs'].get(entry.get('pair_id'))
        venue = evenings.get(pair.get('venue_id')) if pair else None
        if stage == 'awaiting_owner':
            if venue and pair['stage'] == stage:
                notifications.append((venue.event.owner, 'Новая заявка на столик. Ответьте в «Знакомствах» в течение минуты.'))
            continue
        if stage not in messages or (stage == 'offered' and pair['stage'] != stage):
            continue
        recipients = pair['people'] if pair else entry['unmatched']
        message = messages[stage]
        if stage == 'cancelled' and pair.get('cancel_reason') in {'owner_timeout', 'owner_decline'}:
            message = 'Столик не подтверждён. Откройте «Знакомства», чтобы войти снова.'
        notifications.extend((people[person_id].profile.user, message)
                             for person_id in recipients if person_id in people)
        if stage == 'cancelled' and venue and pair.get('requested_at'):
            notifications.append((venue.event.owner, 'Заявка на столик отменена.'))

    if notifications:
        def send_notifications():
            sender = TelegramApiMixin()
            username = settings.TELEGRAM_BOT_USERNAME
            query = urlencode({'start': 'dating_open'})
            for user, message in notifications:
                try:
                    if username:
                        url = f'https://t.me/{username.lstrip("@")}?' + query
                        message += f'\n<a href="{url}">Открыть «Знакомства»</a>'
                    sender.send_to_telegram(message, user=user)
                except Exception:
                    logger.exception('Could not send a dating stage notification')

        transaction.on_commit(send_notifications)


def locked_evenings(now, event=None):
    relevant = Q(ends_at__gte=database_time(now - MEETING_LENGTH))
    if event:
        relevant |= Q(event=event)
    evenings = DatingEvening.objects.select_for_update(of=('self',)).filter(relevant)
    result = {}
    for evening in evenings.select_related('event__owner').order_by('pk'):
        evening.starts_at = aware_time(evening.starts_at)
        evening.ends_at = aware_time(evening.ends_at)
        result[str(evening.event.public_id)] = evening
    return result


def available_venues(evenings, date, people, now, *, admitting=False):
    origins = [departure(person.settings) for person in people]
    if not all(origins):
        return {}
    access = [set(visible_events(person.profile.user).values_list('pk', flat=True)) for person in people]
    common = set.intersection(*access)
    result = {}
    for key, venue in evenings.items():
        if venue.event_id not in common or local_date(venue.starts_at) != date:
            continue
        if admitting and venue.starts_at > now:
            continue
        point = venue.event.latitude, venue.event.longitude
        if None in point or any(distance_km(origin, point) > person.settings.get('radius_km', 5)
                                for origin, person in zip(origins, people)):
            continue
        slots = [slot for slot in time_options(venue, now) if all(
            time_in_availability(slot, person.settings) for person in people
        )]
        if slots:
            result[key] = slots
    return result


def time_in_availability(slot, settings):
    begins = datetime.fromisoformat(slot)
    ends = begins + MEETING_LENGTH
    return any(datetime.fromisoformat(interval['start']) <= begins
               and ends <= datetime.fromisoformat(interval['end'])
               for interval in settings.get('availability', []))


def process_evening(lobby, now, people, evenings, allowed, perform=None):
    @lru_cache(maxsize=None)
    def options(first, second):
        return available_venues(evenings, lobby.date, [people[first], people[second]], now)

    def match_allowed(first, second):
        return allowed(first, second) and bool(options(first, second))

    def priorities(first, second):
        venues = [evenings[key] for key in options(first, second)]
        participants = people[first], people[second]
        favorites = {}
        marks = MeetupPlaceMark.objects.filter(
            user_id__in=[person.profile.user_id for person in participants], liked=True,
            event_id__in=[venue.event_id for venue in venues],
        )
        for mark in marks:
            favorites[mark.event_id] = favorites.get(mark.event_id, 0) + 1
        departures = [departure(person.settings) for person in participants]
        distance = min(max(distance_km(origin, (venue.event.latitude, venue.event.longitude))
                           for origin in departures) for venue in venues)
        return int(2 in favorites.values()), int(1 in favorites.values()), distance

    previous = len(lobby.state.get('history', []))
    for pair in lobby.state.get('pairs', {}).values():
        venue = evenings.get(pair.get('venue_id'))
        if pair['stage'] in ACTIVE_STAGES and venue and any(
            person_id in people and not visible_events(people[person_id].profile.user).filter(pk=venue.event_id).exists()
            for person_id in pair['people']
        ):
            pair.pop('code', None)
            pair['cancel_reason'] = 'incompatible'
            transition(lobby.state, pair, 'cancelled', now)
    starts_at = timezone.make_aware(datetime.combine(lobby.date, time.min))
    advance_evening(lobby, starts_at, now, allowed, match_allowed, priorities)
    for venue_id in lobby.state.pop('paused_venues', []):
        venue = evenings.get(venue_id)
        if venue and venue.enabled:
            venue.enabled = False
            venue.save(update_fields=['enabled'])
    error = None
    try:
        if perform:
            perform()
    except DatingActionError as error:
        return error
    finally:
        lobby.save(update_fields=['state'])
        notify_after_commit(lobby, previous, people, evenings)
    return error


@transaction.atomic
def update_evening(event, profile, action, data, now):
    is_owner = event.owner_id == profile.user_id
    if action == 'configure':
        if not is_owner:
            raise PermissionDenied()
        MeetupEvent.objects.select_for_update().get(pk=event.pk)
    evenings = locked_evenings(now, event)
    event_id = str(event.public_id)
    evening = evenings.get(event_id)
    if action == 'configure':
        try:
            evening = configure(evening, event, data, now)
            evenings[event_id] = evening
        except DatingActionError as error:
            return None, error
    if not evening and action:
        return None, DatingActionError('Dating entry is unavailable.')
    actor = str(profile.uuid)
    if not evening:
        return snapshot(event, None, profile, {}, None, is_owner, evenings, None, {}, {}, now), None

    date = local_date(evening.starts_at)
    lobby, _ = DatingLobby.objects.select_for_update().get_or_create(date=date)
    people = load_people(lobby, profile)

    @lru_cache(maxsize=None)
    def allowed(first, second):
        return compatible_profiles(people, first, second)

    def pair_options(pair):
        if pair and all(person_id in people for person_id in pair['people']):
            return available_venues(evenings, date, [people[key] for key in pair['people']], now)
        return {}

    def lobby_allowed(first, second):
        return allowed(first, second) and bool(available_venues(evenings, date, [people[first], people[second]], now))

    def entry_options():
        if actor in people:
            return available_venues(evenings, date, [people[actor]], now, admitting=True)
        return {}

    def perform():
        if action == 'join' and not entry_options():
            raise DatingActionError('No venues fit your departure point and availability.')
        pair = get_pair(lobby.state, actor)
        if action == 'favorite_venue':
            venue_id = data.get('venue_id')
            favorite = data.get('favorite')
            if not (pair and pair['id'] == data.get('pair_id') and pair['stage'] in {'choosing', 'choosing_time'}
                    and isinstance(venue_id, str) and isinstance(favorite, bool) and venue_id in pair_options(pair)):
                raise DatingActionError('Venue unavailable.')
            MeetupPlaceMark.objects.update_or_create(
                user=profile.user, event=evenings[venue_id].event, defaults={'liked': favorite},
            )
            return
        venues = pair_options(pair) if action == 'vote' else {}
        act(lobby, actor, action, data, now, event_id=event_id, is_owner=is_owner,
            settings=settings_for(profile), allowed=lobby_allowed, venues=venues)
        if action == 'join':
            mark_invite_joined(profile, date, now)
        if action == 'vote' and pair.get('venue_id') in venues:
            key = pair['venue_id']
            pair['venue'] = venue_summary(key, evenings[key])

    error = process_evening(lobby, now, people, evenings, allowed, perform if action and action != 'configure' else None)
    pair = get_pair(lobby.state, actor)
    venues = pair_options(pair) if pair and pair['stage'] in ('choosing', 'choosing_time') else {}
    return snapshot(event, evening, profile, people, lobby_allowed, is_owner, evenings, lobby, venues, entry_options(), now), error


class DatingEventsAPI(DatingAPI):
    def get(self, request):
        profile = actor_profile(request)
        now = aware_time(timezone.now())
        today = local_date(now)
        lobbies = {lobby.date: lobby for lobby in DatingLobby.objects.filter(
            date__range=(today - timedelta(days=1), today),
        )}
        actor = str(profile.uuid)
        prior_ids = set()
        for lobby in lobbies.values():
            if get_pair(lobby.state, actor):
                prior_ids.update(lobby.state.get('people', {}).get(actor, {}).get('entry_events', []))
        events = {event.public_id: event for event in visible_events(request.user)}
        missing = prior_ids.difference(events)
        if missing:
            events.update((event.public_id, event) for event in MeetupEvent.objects.filter(
                public_id__in=missing,
            ).select_related('datingevening'))
        summaries = []
        for event in events.values():
            evening = getattr(event, 'datingevening', None)
            owner = event.owner_id == profile.user_id
            lobby = lobbies.get(local_date(evening.starts_at)) if evening else None
            pair = get_pair(lobby.state, actor) if lobby else None
            has_pair = bool(pair and pair['stage'] in ACTIVE_STAGES and event.public_id in prior_ids)
            owner_pending = bool(owner and lobby and any(
                item['stage'] == 'awaiting_owner' and item.get('venue_id') == event.public_id
                for item in lobby.state.get('pairs', {}).values()
            ))
            if owner or event.public_id in prior_ids or (evening and evening.enabled and aware_time(evening.ends_at) > now):
                summaries.append({**event_summary(event, evening, owner, lobby),
                                  'has_pair': has_pair, 'has_owner_requests': owner_pending})
        return Response({'events': summaries})


class DatingEventAPI(DatingAPI):
    def respond(self, request, event_id, action=None):
        profile = actor_profile(request)
        event = visible_events(request.user).filter(public_id=event_id).first()
        if not event:
            event = previously_joined_event(profile, event_id)
            if not event or action in ('configure', 'join'):
                raise NotFound()
        result, error = update_evening(event, profile, action, request.data, aware_time(timezone.now()))
        if error:
            raise ValidationError({'detail': str(error)})
        return Response(result)

    def get(self, request, event_id):
        return self.respond(request, event_id)

    def post(self, request, event_id):
        action = request.data.get('action')
        if not isinstance(action, str) or not action:
            raise ValidationError({'detail': 'Invalid action.'})
        return self.respond(request, event_id, action)


@transaction.atomic
def advance_deadlines():
    now = aware_time(timezone.now())
    evenings = locked_evenings(now)
    today = local_date(now)
    lobbies = DatingLobby.objects.select_for_update().filter(date__range=(today - timedelta(days=1), today))
    for lobby in lobbies:
        people = load_people(lobby)
        process_evening(lobby, now, people, evenings, lambda a, b: compatible_profiles(people, a, b))


def previously_joined_event(profile, event_id):
    evening = DatingEvening.objects.filter(event__public_id=event_id).select_related('event').first()
    if not evening:
        return None
    date = local_date(evening.starts_at)
    lobby = DatingLobby.objects.filter(date=date).first()
    if not lobby:
        return None
    participant = lobby.state.get('people', {}).get(str(profile.uuid), {})
    return evening.event if event_id in participant.get('entry_events', []) else None
