import random
from collections.abc import Mapping
from datetime import timedelta
from html import escape
from math import asin, cos, radians, sin, sqrt

from django.conf import settings
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Count, F, OuterRef, Q, Subquery
from django.utils import timezone
from django.utils.crypto import constant_time_compare
from rest_framework.exceptions import NotAuthenticated, NotFound, ValidationError as APIValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from contact.models import CurrentState

from .models import MeetupAssignment, MeetupEvent, MeetupPersonMark, MeetupPlaceMark, MeetupSuggestion, Oauth, Profile, TelegramApiMixin, TgGroup
from .service_maps import GroupMapAPI, ServiceParticipantPointAPI
from .views import RentalVisibilityMixin


def choose_event(events, traces, marks, trusted_owner_ids):
    """Prefer trusted hosts, then rank by current participants' fresh traces."""
    events = {event.pk: event for event in events}
    blocked = set()
    scores = {}
    for event_id, person_id, assigned_at in traces:
        outgoing, incoming = marks.get(person_id, ({}, {}))
        if outgoing.get('excluded') or incoming.get('excluded'):
            blocked.add(event_id)
            continue
        priority = int(bool(outgoing.get('meet'))) + int(bool(incoming.get('meet')))
        score = (-priority, assigned_at)
        if event_id not in scores or score < scores[event_id]:
            scores[event_id] = score

    eligible = events.keys() - blocked
    if not eligible:
        return None
    preferred = {event_id for event_id in eligible if events[event_id].owner_id in trusted_owner_ids}
    eligible = preferred or eligible
    ranked = eligible & scores.keys()
    if ranked:
        best = min(scores[event_id] for event_id in ranked)
        eligible = {event_id for event_id in ranked if scores[event_id] == best}
    return events[random.choice(sorted(eligible))]


def event_data(event):
    if event is None:
        return None
    return {
        'id': event.pk,
        'public_id': event.public_id,
        'address': event.address,
        'latitude': event.latitude,
        'longitude': event.longitude,
    }




def within_go_radius(center, event):
    latitude, longitude = map(radians, center)
    event_latitude, event_longitude = map(radians, (event.latitude, event.longitude))
    haversine = sin((event_latitude - latitude) / 2) ** 2 + (
        cos(latitude) * cos(event_latitude) * sin((event_longitude - longitude) / 2) ** 2
    )
    return 2 * 6371 * asin(sqrt(min(1, haversine))) <= 50


def map_event_data(event, request):
    try:
        photo = event.owner.profile.choose_thumb(request, put_default_avatar=True)
    except Profile.DoesNotExist:
        photo = ''
    owned = event.owner_id == request.user.pk
    return dict(event_data(event), title=event.title or event.address, status=event.status,
                enabled=event.enabled, owned=owned, photo_url=photo)


def send_assignment(actor, event):
    telegram = TelegramApiMixin()
    bot = telegram.get_bot_username()
    if bot:
        return telegram.send_location(actor, event.latitude, event.longitude, reply_markup={
            'inline_keyboard': [[{'text': event.title or event.address,
                                  'url': f'https://t.me/{bot}?startapp=e_{event.public_id}'}]],
        })
    return False


def current_meetup_assignments():
    # Legacy rows can include an old assignment from another publication group.
    latest = MeetupAssignment.objects.filter(user_id=OuterRef('user_id')).order_by('-assigned_at', '-pk')
    return MeetupAssignment.objects.filter(pk=Subquery(latest.values('pk')[:1]))


def notify_owners(event_ids):
    events = MeetupEvent.objects.filter(pk__in=event_ids).select_related('owner')
    visibility = RentalVisibilityMixin()
    telegram = TelegramApiMixin()
    for event in events:
        hidden_ids = visibility.rental_mistrust_owner_ids(event.owner)
        count = current_meetup_assignments().filter(event=event).exclude(user_id__in=hidden_ids).count()
        telegram.send_to_telegram(
            'Вечерняя встреча «{}». Сейчас назначено участников: {}.'.format(escape(event.address), count),
            user=event.owner,
        )

def go_candidate_query(actor, events, visible_event_ids, hidden_ids, enforce_radius):
    candidates = events.filter(pk__in=visible_event_ids, enabled=True).exclude(
        owner_id__in=hidden_ids,
    ).exclude(meetupplacemark__in=MeetupPlaceMark.objects.filter(user=actor, excluded=True))
    if enforce_radius:
        candidates = candidates.filter(latitude__range=(-90, 90), longitude__range=(-180, 180))
    return candidates


def go_eligibility(actor, candidates, hidden_ids, center):
    if center is not None:
        candidates = [candidate for candidate in candidates if within_go_radius(center, candidate)]
    now = timezone.now()
    traces = list(current_meetup_assignments().filter(
        event__in=candidates, assigned_at__gt=now - timedelta(hours=4),
    ).filter(
        Q(event__moved_at__isnull=True) | Q(assigned_at__gte=F('event__moved_at')),
    ).exclude(
        user=actor,
    ).values_list('event_id', 'user_id', 'assigned_at'))
    people = {person_id for _, person_id, _ in traces}
    marks = {}
    for mark in MeetupPersonMark.objects.filter(
        Q(user=actor, target_id__in=people) | Q(target=actor, user_id__in=people),
    ).values('user_id', 'target_id', 'meet', 'excluded'):
        outgoing = mark['user_id'] == actor.pk
        person_id = mark['target_id'] if outgoing else mark['user_id']
        marks.setdefault(person_id, [{}, {}])[0 if outgoing else 1] = mark
    excluded_people = {
        person_id for person_id, (outgoing, incoming) in marks.items()
        if outgoing.get('excluded') or incoming.get('excluded')
    }
    blocked = {
        event_id for event_id, person_id, _ in traces
        if person_id in hidden_ids or person_id in excluded_people
    }
    candidates = [candidate for candidate in candidates if candidate.pk not in blocked]
    history = dict(MeetupSuggestion.objects.filter(
        user=actor, event__in=candidates,
    ).values_list('event_id', 'suggested_at'))
    if candidates:
        oldest = min((candidate.pk in history, history.get(candidate.pk)) for candidate in candidates)
        candidates = [
            candidate for candidate in candidates
            if (candidate.pk in history, history.get(candidate.pk)) == oldest
        ]
    liked_ids = set(MeetupPlaceMark.objects.filter(
        user=actor, event__in=candidates, liked=True,
    ).values_list('event_id', flat=True))
    candidates = [candidate for candidate in candidates if candidate.pk in liked_ids] or candidates
    trusted_owner_ids = set(CurrentState.objects.filter(
        user_from=actor,
        user_to_id__in={candidate.owner_id for candidate in candidates},
        is_reverse=False,
        attitude=CurrentState.TRUST,
    ).values_list('user_to_id', flat=True))
    return candidates, traces, marks, trusted_owner_ids, now


class MeetupsAPI(RentalVisibilityMixin, APIView):
    http_method_names = ('get', 'post', 'head', 'options')
    permission_classes = ()

    def actor(self, request):
        if request.user.is_authenticated:
            return request.user
        token = request.data.get('tg_token')
        expected = settings.TELEGRAM_BOT_TOKEN
        if request.method != 'POST' or not expected or not isinstance(token, str) or not constant_time_compare(token, expected):
            raise NotAuthenticated()
        try:
            return User.objects.get(profile__uuid=request.data.get('user_uuid'), is_active=True)
        except (User.DoesNotExist, ValidationError):
            raise NotAuthenticated()

    def get(self, request):
        actor = self.actor(request)
        if request.query_params.get('groups') == '1':
            groups = self.member_groups(actor)
            return Response({'groups': [
                {'chat_id': str(chat_id), 'title': title}
                for chat_id, title in groups.order_by('title', 'pk').values_list('chat_id', 'title')
            ]})
        if request.query_params.get('action') == 'shared':
            event = self.shared_event(request, actor, request.query_params)
            if not event.enabled:
                return Response({'event': dict(
                    map_event_data(event, request), read_only=True,
                )})
            mark = MeetupPlaceMark.objects.filter(user=actor, event=event).first()
            return Response({'event': dict(self.public_event_data(event, request, mark), read_only=False)})
        if 'target_uuid' in request.query_params:
            return self.person(actor, request.query_params)
        action = 'mine' if request.query_params.get('action') == 'mine' else 'state'
        return self.group_action(request, actor, action, request.query_params)

    def post(self, request):
        data = request.data
        if not isinstance(data, Mapping):
            raise APIValidationError('Expected an object.')
        actor = self.actor(request)
        action = data.get('action')
        if action == 'assignment':
            events = MeetupEvent.objects.exclude(owner_id__in=self.rental_mistrust_owner_ids(actor))
            current = self.current_assignment(actor, events)
            return Response({'assignment': event_data(current.event if current else None)})
        if action in ('place', 'send_location', 'share_location') and data.get('shared') is True:
            event = self.shared_event(request, actor, data)
            if action != 'place':
                return self.location_action(actor, event, data)
            if not event.enabled:
                raise NotFound()
            return self.place(actor, event, data)
        if action in ('person', 'person_state'):
            return self.person(actor, data, write=action == 'person')
        return self.group_action(request, actor, action, data)

    @staticmethod
    def member_groups(actor):
        memberships = Oauth.objects.filter(user=actor, provider=Oauth.PROVIDER_TELEGRAM)
        return TgGroup.objects.filter(pk__in=memberships.values('groups'), type__in=('group', 'supergroup'))

    def shared_event(self, request, actor, data):
        public_id = data.get('event_id') if request.method in ('GET', 'HEAD') else data.get('public_id')
        if not isinstance(public_id, str) or len(public_id) != 9 or not public_id.startswith('m'):
            raise NotFound()
        event = MeetupEvent.objects.filter(
            public_id=public_id,
        ).exclude(archived=True).exclude(owner_id__in=self.rental_mistrust_owner_ids(actor)).select_related('owner__profile').first()
        if not event:
            raise NotFound()
        return event

    @staticmethod
    def public_event_data(event, request, mark):
        return dict(map_event_data(event, request),
                    liked=bool(mark and mark.liked), excluded=bool(mark and mark.excluded))

    def place(self, actor, event, data):
        mark, _ = MeetupPlaceMark.objects.update_or_create(
            user=actor, event=event, defaults=self.mark(data, ('liked', 'excluded')),
        )
        return Response({'liked': mark.liked, 'excluded': mark.excluded})

    def group_action(self, request, actor, action, data):
        if action == 'go' and data.get('participate') is not True:
            raise APIValidationError('Explicit participation is required.')
        if action in ('create', 'move', 'archive') and not request.user.is_authenticated:
            raise NotAuthenticated()
        if action in ('place', 'send_location', 'share_location') and data.get('mine') is True:
            return self.public_action(request, actor, action, data, MeetupEvent.objects.filter(owner=actor))
        if data.get('scope') == 'world' and action in ('state', 'mine', 'go', 'place', 'send_location', 'share_location'):
            world_events = MeetupEvent.objects.filter(
                enabled=True, owner__is_active=True, owner__profile__owner__isnull=True,
            ).exclude(archived=True).exclude(owner_id__in=self.rental_mistrust_owner_ids(actor))
            if action != 'mine':
                response = self.public_action(request, actor, action, data, world_events)
                if action == 'state':
                    response.data['total_count'] = sum(not event['excluded'] for event in response.data['events'])
                return response
            owners = Q(pk__in=world_events)
            total_count = world_events.exclude(
                meetupplacemark__in=MeetupPlaceMark.objects.filter(user=actor, excluded=True),
            ).count()
        elif action in ('state', 'mine', 'go', 'place', 'send_location', 'share_location', 'create'):
            group_map = GroupMapAPI()
            profiles = None
            if action != 'mine' or data.get('chat_id') or data.get('chat_instance') or data.get('scope'):
                profiles = group_map.map_data(
                    request, actor, data, profiles_only=True, members_only=True,
                    require_viewer_point=False, require_profile_point=False,
                )
            if isinstance(profiles, Response) and action != 'mine':
                return profiles
            if action == 'create':
                return self.create(request, actor, data)
            owners = Q(owner_id__in=[])
            if profiles is not None and not isinstance(profiles, Response) and (
                data.get('scope') != 'custom' or data.get('sources') or data.get('group_ids')
            ):
                owners = Q(owner_id__in=profiles.values('user_id'))
            if action in ('state', 'mine'):
                total_owners = owners
                if profiles is not None and not isinstance(profiles, Response) and (
                    data.get('filters') == '1' or data.get('scope') == 'custom'
                ):
                    # The checklist's All option is the complement of the selected sources.
                    all_profiles = group_map.map_data(
                        request, actor, {'scope': 'all'}, profiles_only=True, members_only=True,
                        require_viewer_point=False, require_profile_point=False,
                    )
                    total_owners = Q(owner_id__in=all_profiles.values('user_id'))
                visible_events = total_owners & Q(enabled=True, archived=False)
                total_count = MeetupEvent.objects.filter(Q(owner=actor) | visible_events).count()
            if action != 'mine':
                response = self.public_action(request, actor, action, data, MeetupEvent.objects.filter(owners))
                if action == 'state':
                    response.data['total_count'] = total_count
                return response
        if action == 'mine':
            hidden_ids = self.rental_mistrust_owner_ids(actor)
            owned = MeetupEvent.objects.filter(owner=actor).select_related('owner__profile').annotate(
                count=Count('meetupassignment', filter=(
                    Q(meetupassignment__in=current_meetup_assignments())
                    & ~Q(meetupassignment__user_id__in=hidden_ids)
                )),
            )
            marks = {mark.event_id: mark for mark in MeetupPlaceMark.objects.filter(user=actor, event__owner=actor)}
            current = self.current_assignment(actor, MeetupEvent.objects.filter(owners | Q(owner=actor), archived=False))
            return Response({'total_count': total_count, 'assignment': event_data(current.event if current else None), 'events': [
                dict(map_event_data(event, request), count=event.count, owned=True,
                     liked=bool(event.pk in marks and marks[event.pk].liked),
                     excluded=bool(event.pk in marks and marks[event.pk].excluded))
                for event in owned.order_by('pk')
            ]})
        if action == 'submit':
            return self.submit(actor, data)
        if action in ('toggle', 'move', 'archive'):
            return self.event_action(actor, action, data)
        raise APIValidationError('Invalid action.')

    @staticmethod
    def event_id(data):
        event_id = str(data.get('event_id', ''))
        if not event_id.isascii() or not event_id.isdecimal() or len(event_id) > 19 or not 0 < int(event_id) < 2**63:
            raise APIValidationError('Invalid event_id.')
        return int(event_id)

    def location_action(self, actor, event, data):
        if data['action'] == 'share_location':
            message_id = TelegramApiMixin().prepare_location(actor, data.get('telegram_user_id'), event)
            if not message_id:
                return Response({'detail': 'Не удалось подготовить точку для отправки.'}, status=502)
            return Response({'prepared_message_id': message_id})
        if not send_assignment(actor, event):
            return Response({'detail': 'Не удалось отправить точку в Telegram.'}, status=502)
        return Response({'status': 'sent'})

    def public_action(self, request, actor, action, data, events):
        events = events.exclude(archived=True)
        if action in ('place', 'send_location', 'share_location'):
            candidates = events.filter(pk=self.event_id(data)).exclude(owner_id__in=self.rental_mistrust_owner_ids(actor))
            if action != 'place':
                candidates = candidates.filter(Q(enabled=True) | Q(owner=actor))
            else:
                candidates = candidates.filter(enabled=True)
            event = candidates.first()
            if not event:
                raise NotFound()
            if action != 'place':
                return self.location_action(actor, event, data)
            return self.place(actor, event, data)
        if action == 'go':
            return self.go(actor, events, data.get('visible_event_ids'), enforce_radius=data.get('scope') == 'world')
        return self.state(request, actor, events)

    @staticmethod
    def current_assignment(actor, events):
        return current_meetup_assignments().filter(user=actor, event__in=events).select_related('event').first()

    def state(self, request, actor, events):
        current = self.current_assignment(actor, events)
        events = events.filter(enabled=True).select_related('owner__profile').order_by('pk')
        marks = {mark.event_id: mark for mark in MeetupPlaceMark.objects.filter(user=actor, event__in=events)}
        return Response({
            'events': [
                self.public_event_data(event, request, marks.get(event.pk)) for event in events
            ],
            'assignment': event_data(current.event if current else None),
        })

    @staticmethod
    def mark(data, allowed):
        field, value = data.get('mark'), data.get('value')
        if field not in allowed or type(value) is not bool:
            raise APIValidationError('Invalid mark or value.')
        return {field: value}

    def person(self, actor, data, write=False):
        try:
            target = User.objects.filter(
                is_active=True, profile__owner__isnull=True, profile__uuid=data.get('target_uuid'),
            ).exclude(pk=actor.pk).first()
        except ValidationError:
            target = None
        if not target or target.pk in self.rental_mistrust_owner_ids(actor):
            raise NotFound()
        if write:
            defaults = self.mark(data, ('meet', 'excluded'))
            mark, _ = MeetupPersonMark.objects.update_or_create(user=actor, target=target, defaults=defaults)
        else:
            mark = MeetupPersonMark.objects.filter(user=actor, target=target).first()
        return Response({'meet': bool(mark and mark.meet), 'excluded': bool(mark and mark.excluded)})

    @staticmethod
    def location(data):
        coordinates = ServiceParticipantPointAPI.coordinates(data)
        if coordinates is None:
            raise APIValidationError('Invalid coordinates.')
        latitude, longitude = coordinates
        address = data.get('address', f'{latitude:.6f}, {longitude:.6f}')
        if not isinstance(address, str) or not 1 <= len(address.strip()) <= 255:
            raise APIValidationError('Invalid address.')
        return {'address': address.strip(), 'latitude': latitude, 'longitude': longitude}

    @staticmethod
    def title(data):
        title = data.get('title')
        if not isinstance(title, str) or not 1 <= len(title.strip()) <= 255:
            raise APIValidationError('Invalid title.')
        return title.strip()

    def create(self, request, actor, data):
        location = self.location(data)
        title = self.title(data)
        with transaction.atomic():
            User.objects.select_for_update().get(pk=actor.pk)
            event, _ = MeetupEvent.objects.get_or_create(
                owner=actor, title=title, archived=False, enabled=True, **location,
            )
        return Response({
            'event': dict(map_event_data(event, request), liked=False, excluded=False),
        }, status=201)

    @staticmethod
    def submit(actor, data):
        address = data.get('address')
        coordinates = ServiceParticipantPointAPI.coordinates(data)
        if not isinstance(address, str) or not 1 <= len(address.strip()) <= 255 or coordinates is None:
            raise APIValidationError('Invalid address or coordinates.')
        event = MeetupEvent.objects.create(owner=actor, address=address.strip(),
                                           latitude=coordinates[0], longitude=coordinates[1],
                                           enabled=True)
        return Response({
            'id': event.pk, 'public_id': event.public_id, 'review_chat_id': None, 'published': True,
        }, status=201)

    def event_action(self, actor, action, data):
        events = MeetupEvent.objects.filter(pk=self.event_id(data), owner=actor).exclude(archived=True)
        if action == 'archive':
            if not events.update(archived=True, enabled=False):
                raise NotFound()
            return Response({'status': 'archived'})
        if action == 'move':
            location = self.location(data)
            if 'title' in data:
                location['title'] = self.title(data)
            with transaction.atomic():
                event = events.select_for_update().first()
                if event is None:
                    raise NotFound()
                changes = location.copy()
                if (event.latitude, event.longitude) != (location['latitude'], location['longitude']):
                    changes['moved_at'] = timezone.now()
                events.update(**changes)
            return Response(location)
        value = data.get('value')
        if type(value) is not bool:
            raise APIValidationError('Invalid value.')
        if not events.update(enabled=value):
            raise NotFound()
        return Response({'enabled': value})

    @transaction.atomic
    def go(self, actor, events, visible_event_ids, *, enforce_radius=False):
        if not isinstance(visible_event_ids, list) or any(
            type(event_id) is not int or not 0 < event_id < 2 ** 63 for event_id in visible_event_ids
        ):
            raise APIValidationError('Visible event IDs must be a list of positive integers.')

        # Serialize retries for the actor, and matching within each publication group.
        User.objects.select_for_update().get(pk=actor.pk)
        center = None
        if enforce_radius:
            center = Profile.objects.filter(
                user=actor, latitude__range=(-90, 90), longitude__range=(-180, 180),
            ).values_list('latitude', 'longitude').first()
            if center is None:
                return Response({'status': 'no_match', 'assignment': None})
        assignments = MeetupAssignment.objects.filter(user=actor)
        previous = list(assignments.order_by('-assigned_at', '-pk').only('event_id', 'group_id'))
        current = previous[0] if previous else None
        hidden_ids = self.rental_mistrust_owner_ids(actor)
        candidates = go_candidate_query(actor, events, visible_event_ids, hidden_ids, enforce_radius)
        groups = TgGroup.objects.filter(
            Q(pk__in=candidates.values('group_id')) | Q(pk__in={assignment.group_id for assignment in previous}),
        )
        list(groups.order_by('pk').select_for_update().values_list('pk', flat=True))
        candidates = list(candidates.order_by('pk').select_for_update(of=('self',)))
        candidates, traces, marks, trusted_owner_ids, now = go_eligibility(
            actor, candidates, hidden_ids, center,
        )
        event = choose_event(candidates, traces, marks, trusted_owner_ids)
        if event is None:
            return Response({'status': 'no_match', 'assignment': None})

        MeetupSuggestion.objects.update_or_create(user=actor, event=event, defaults={'suggested_at': now})
        if current and current.event_id == event.pk:
            assignment = current
        else:
            assignment, _ = MeetupAssignment.objects.update_or_create(
                user=actor, group_id=event.group_id, defaults={'event': event, 'assigned_at': now},
            )
        assignments.exclude(pk=assignment.pk).delete()
        transaction.on_commit(lambda: send_assignment(actor, event), robust=True)
        affected = {event.pk} ^ {previous_assignment.event_id for previous_assignment in previous}
        if affected:
            transaction.on_commit(lambda: notify_owners(affected), robust=True)
        return Response({'status': 'assigned', 'assignment': event_data(event)})
