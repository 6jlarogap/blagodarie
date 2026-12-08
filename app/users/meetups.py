import random
from collections.abc import Mapping
from datetime import timedelta
from html import escape

from django.conf import settings
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Count, F, Q
from django.utils import timezone
from django.utils.crypto import constant_time_compare, salted_hmac
from rest_framework.exceptions import NotAuthenticated, NotFound, PermissionDenied, ValidationError as APIValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from .evening import EveningAPI
from .models import MeetupAssignment, MeetupEvent, MeetupPersonMark, MeetupPlaceMark, Oauth, Profile, TelegramApiMixin, TgGroup
from .service_maps import GroupMapAPI, ServiceParticipantPointAPI
from .views import ApiAuthTelegram, RentalVisibilityMixin


def choose_event(events, traces, marks):
    """Choose from eligible events using the current participants' fresh traces."""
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
        'address': event.address,
        'latitude': event.latitude,
        'longitude': event.longitude,
    }


def event_share_token(event):
    return salted_hmac('meetup-event-share', f'{event.pk}:{event.owner_id}', algorithm='sha256').hexdigest()


def map_event_data(event, request):
    try:
        photo = event.owner.profile.choose_thumb(request, put_default_avatar=True)
    except Profile.DoesNotExist:
        photo = ''
    owned = event.owner_id == request.user.pk
    data = dict(event_data(event), title=event.title or event.address, status=event.status,
                owned=owned, photo_url=photo, pending=not event.approved)
    if owned and not event.approved and not event.archived:
        data['share_token'] = event_share_token(event)
    return data


def notify_owners(event_ids):
    events = MeetupEvent.objects.filter(pk__in=event_ids).select_related('owner')
    visibility = RentalVisibilityMixin()
    telegram = TelegramApiMixin()
    for event in events:
        hidden_ids = visibility.rental_mistrust_owner_ids(event.owner)
        count = MeetupAssignment.objects.filter(event=event).exclude(user_id__in=hidden_ids).count()
        telegram.send_to_telegram(
            'Вечерняя встреча «{}». Сейчас назначено участников: {}.'.format(escape(event.address), count),
            user=event.owner,
        )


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
            if not (event.approved and event.enabled):
                return Response({'event': dict(
                    event_data(event), title=event.title or event.address, read_only=True,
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
            profiles = GroupMapAPI().map_data(
                request, actor, {'scope': 'custom', 'sources': 'mine,personal'}, profiles_only=True, members_only=True,
            )
            events = MeetupEvent.objects.filter(owner_id__in=profiles.values('user_id'), approved=True)
            current = self.current_assignment(actor, events)
            return Response({'assignment': event_data(current.event if current else None)})
        if action == 'place' and data.get('shared') is True:
            event = self.shared_event(request, actor, data)
            if not (event.approved and event.enabled):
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
        event_id = self.event_id(data)
        event = MeetupEvent.objects.filter(pk=event_id, archived=False).select_related('owner__profile').first()
        if not event:
            raise NotFound()
        if event.owner_id == actor.pk:
            return event
        group_ids = ','.join(map(str, self.member_groups(actor).values_list('chat_id', flat=True)))
        profiles = GroupMapAPI().map_data(
            request, actor, {'scope': 'custom', 'sources': 'mine,personal', 'group_ids': group_ids},
            profiles_only=True, members_only=True, require_viewer_point=False,
        )
        if isinstance(profiles, Response) or not profiles.filter(user_id=event.owner_id).exists():
            raise NotFound()
        if not event.approved:
            token = data.get('share_token')
            if not isinstance(token, str) or not constant_time_compare(token, event_share_token(event)):
                raise NotFound()
        return event

    @staticmethod
    def public_event_data(event, request, mark):
        return dict(map_event_data(event, request), approved=event.approved,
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
        if action == 'place' and data.get('mine') is True:
            return self.public_action(request, actor, action, data, MeetupEvent.objects.filter(
                owner=actor, enabled=True,
            ))
        if action in ('state', 'go', 'place', 'create'):
            if data.get('scope') == 'all':
                data = dict(data.items(), scope='custom', sources='', group_ids='')
            elif data.get('scope') == 'custom' and isinstance(data.get('sources', ''), str):
                sources = ','.join(source for source in data.get('sources', '').split(',') if source and source != 'all')
                data = dict(data.items(), sources=sources)
            profiles = GroupMapAPI().map_data(request, actor, data, profiles_only=True, members_only=True)
            if isinstance(profiles, Response):
                return profiles
            if action == 'create':
                return self.create(request, actor, data)
            owners = Q(owner_id__in=profiles.values('user_id'))
            if data.get('scope') == 'custom' and not (data.get('sources') or data.get('group_ids')):
                owners = Q(owner_id__in=[])
            elif action in ('state', 'place'):
                owners |= Q(owner=actor, enabled=True)
            return self.public_action(request, actor, action, data, MeetupEvent.objects.filter(owners))
        if action == 'mine':
            hidden_ids = self.rental_mistrust_owner_ids(actor)
            owned = MeetupEvent.objects.filter(owner=actor).annotate(
                count=Count('meetupassignment', filter=~Q(meetupassignment__user_id__in=hidden_ids)),
            )
            marks = {mark.event_id: mark for mark in MeetupPlaceMark.objects.filter(user=actor, event__owner=actor)}
            return Response({'events': [
                dict(event_data(event), title=event.title or event.address, status=event.status, approved=event.approved,
                     enabled=event.enabled, count=event.count,
                 share_token=event_share_token(event) if not event.approved and not event.archived else None, liked=bool(event.pk in marks and marks[event.pk].liked),
                     excluded=bool(event.pk in marks and marks[event.pk].excluded))
                for event in owned.order_by('pk')
            ]})
        if action == 'submit':
            return self.submit(actor, data)
        if action in ('toggle', 'move', 'archive', 'review', 'approve'):
            group = None
            if action in ('review', 'approve'):
                group, error = EveningAPI().group(request, user=actor)
                if error is not None:
                    return error
            return self.event_action(group, actor, action, data)
        raise APIValidationError('Invalid action.')

    @staticmethod
    def event_id(data):
        event_id = str(data.get('event_id', ''))
        if not event_id.isascii() or not event_id.isdecimal() or len(event_id) > 19 or not 0 < int(event_id) < 2**63:
            raise APIValidationError('Invalid event_id.')
        return int(event_id)

    def public_action(self, request, actor, action, data, events):
        events = events.filter(approved=True).exclude(archived=True)
        if action == 'place':
            events = events.filter(enabled=True)
            event = MeetupEvent.objects.filter(pk=self.event_id(data), archived=False).filter(
                Q(pk__in=events.values('pk')) | Q(owner=actor, enabled=True, approved=False),
            ).first()
            if not event:
                raise NotFound()
            return self.place(actor, event, data)
        if action == 'go':
            return self.go(actor, events)
        return self.state(request, actor, events)

    @staticmethod
    def current_assignment(actor, events):
        return MeetupAssignment.objects.filter(user=actor, event__in=events).select_related(
            'event',
        ).order_by('-assigned_at', '-pk').first()

    def state(self, request, actor, events):
        current = self.current_assignment(actor, events)
        events = MeetupEvent.objects.filter(enabled=True).exclude(archived=True).filter(
            Q(pk__in=events.values('pk')) | Q(owner=actor, approved=False),
        ).select_related('owner__profile').order_by('pk')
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
                owner=actor, title=title, archived=False, approved=True, enabled=True, **location,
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
                                           approved=True, enabled=True)
        return Response({'id': event.pk, 'review_chat_id': None, 'published': True}, status=201)

    def event_action(self, group, actor, action, data):
        events = MeetupEvent.objects.filter(pk=self.event_id(data)).exclude(archived=True)
        if action in ('review', 'approve'):
            oauth = Oauth.objects.filter(user=actor, provider=Oauth.PROVIDER_TELEGRAM).first()
            if not oauth or not ApiAuthTelegram.record_group_membership(oauth, group.chat_id, moderator=True):
                raise PermissionDenied()
            shared_group_owners = Oauth.objects.filter(
                provider=Oauth.PROVIDER_TELEGRAM, groups=group,
            ).values('user_id')
            events = events.filter(Q(group=group) | Q(group__isnull=True, owner_id__in=shared_group_owners))
            event = events.values('id', 'address', 'approved', 'enabled').first()
            if not event:
                raise NotFound()
            if action == 'review':
                return Response(event)
            events.filter(approved=False).update(approved=True, enabled=True)
            return Response({'approved': True})
        events = events.filter(owner=actor)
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
        changes = {'enabled': value, 'approved': True} if value else {'enabled': value}
        if not events.update(**changes):
            raise NotFound()
        return Response({'enabled': value})

    @transaction.atomic
    def go(self, actor, events):
        # Serialize retries for the actor, and matching within each publication group.
        User.objects.select_for_update().get(pk=actor.pk)
        current = self.current_assignment(actor, events)
        candidates = events.filter(
            enabled=True, meetupplacemark__user=actor,
            meetupplacemark__liked=True, meetupplacemark__excluded=False,
        ).exclude(pk=current.event_id if current else None)
        groups = TgGroup.objects.filter(
            Q(pk__in=candidates.values('group_id')) | Q(pk=current.group_id if current else None),
        )
        list(groups.order_by('pk').select_for_update().values_list('pk', flat=True))
        candidates = list(candidates.order_by('pk').select_for_update(of=('self',)))
        now = timezone.now()
        hidden_ids = self.rental_mistrust_owner_ids(actor)
        traces = list(MeetupAssignment.objects.filter(
            event__in=candidates, assigned_at__gt=now - timedelta(hours=4),
        ).filter(
            Q(event__moved_at__isnull=True) | Q(assigned_at__gte=F('event__moved_at')),
        ).exclude(Q(user=actor) | Q(user_id__in=hidden_ids)).values_list('event_id', 'user_id', 'assigned_at'))
        people = {person_id for _, person_id, _ in traces}
        marks = {}
        for mark in MeetupPersonMark.objects.filter(
            Q(user=actor, target_id__in=people) | Q(target=actor, user_id__in=people),
        ).values('user_id', 'target_id', 'meet', 'excluded'):
            outgoing = mark['user_id'] == actor.pk
            person_id = mark['target_id'] if outgoing else mark['user_id']
            marks.setdefault(person_id, [{}, {}])[0 if outgoing else 1] = mark
        event = choose_event(candidates, traces, marks)
        if event is None:
            return Response({'status': 'no_match', 'assignment': event_data(current.event if current else None)})

        old_assignment = MeetupAssignment.objects.filter(group_id=event.group_id, user=actor).first()
        affected = {event.pk}
        if old_assignment:
            affected.add(old_assignment.event_id)
        if current and current.group_id != event.group_id:
            affected.add(current.event_id)
            current.delete()
        MeetupAssignment.objects.update_or_create(group_id=event.group_id, user=actor,
                                                 defaults={'event': event, 'assigned_at': now})
        transaction.on_commit(lambda: notify_owners(affected), robust=True)
        return Response({'status': 'assigned', 'assignment': event_data(event)})
