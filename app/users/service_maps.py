import math
import re
from uuid import UUID

from django.conf import settings
from django.db import transaction
from django.db.models import Count, Q
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from contact.models import CurrentState
from .group_chat_instances import get_visitors
from .models import GroupOfferInterest, Oauth, Profile, RentalOffer, RentalReservationIntent, ServiceBooking, TelegramApiMixin, TgGroup
from .views import RentalVisibilityMixin


class GroupMapAPI(RentalVisibilityMixin, APIView):
    permission_classes = (IsAuthenticated,)

    def get(self, request):
        return self.map_data(request, request.user, request.query_params)

    def map_data(self, request, user, params, profiles_only=False, members_only=False, *, require_viewer_point=True, require_profile_point=True):
        scope = params.get('scope')
        if scope is not None and not isinstance(scope, str):
            return Response({'detail': 'Invalid scope.'}, status=400)
        checklist = params.get('filters') == '1'
        include_viewer = checklist and require_profile_point and (profiles_only or not params.get('profile_uuid'))
        viewer_id = user.pk if include_viewer else None
        hidden_ids = self.rental_mistrust_owner_ids(user)
        telegram = Oauth.objects.filter(provider=Oauth.PROVIDER_TELEGRAM)
        groups = TgGroup.objects.filter(pk__in=telegram.filter(user=user).values('groups'))
        member_groups = groups.filter(type__in=('group', 'supergroup'))
        if checklist:
            other_members = telegram.exclude(user=user)
            member_groups = member_groups.filter(pk__in=other_members.values('groups'))
            located_profiles = self.visible_points(Profile.objects.all(), hidden_ids)
            located_memberships = other_members.filter(user_id__in=located_profiles.values('user_id')).values('groups')
            listed_groups = member_groups.filter(pk__in=located_memberships)
        selected_groups = member_groups.none()
        visitors = None
        sources = {'source' if scope is None else scope}
        if scope == 'custom':
            source_param = params.get('sources', '')
            group_ids_param = params.get('group_ids', '')
            if not isinstance(source_param, str) or not isinstance(group_ids_param, str):
                return Response({'detail': 'Invalid map filters.'}, status=400)
            sources = set(filter(None, source_param.split(',')))
            chat_ids = set(filter(None, group_ids_param.split(',')))
            if any(not re.fullmatch(r'-?\d{1,19}', chat_id) or not -(2**63) <= int(chat_id) < 2**63
                   for chat_id in chat_ids):
                return Response({'detail': 'Invalid group_ids.'}, status=400)
            selected_groups = member_groups.filter(chat_id__in=chat_ids)
            if chat_ids and selected_groups.count() != len(chat_ids):
                return Response({'detail': 'Group membership required.'}, status=403)
        if sources - {'all', 'mine', 'personal', 'source'}:
            return Response({'detail': 'Invalid scope.'}, status=400)
        excluded_group_members = None
        if checklist and 'mine' in sources and not members_only:
            excluded_group_members = telegram.filter(groups__in=selected_groups).values('user_id')
        launch_group_chat_id = None
        if 'source' in sources:
            source_groups, visitors, error = self.source(
                user, params, groups, listed_groups if checklist else None, members_only=members_only,
            )
            if error is not None:
                return error
            if checklist:
                launch_group_chat_id = source_groups.filter(pk__in=listed_groups).values_list('chat_id', flat=True).first()
                if launch_group_chat_id is not None:
                    visitors = None
            if members_only:
                source_groups = source_groups.filter(type__in=('group', 'supergroup'))
            selected_groups |= source_groups
        if 'mine' in sources:
            selected_groups |= member_groups

        personal = Q()
        if checklist or 'personal' in sources:
            trusted = CurrentState.objects.filter(attitude=CurrentState.TRUST, is_reverse=False)
            personal = (
                Q(user_id__in=trusted.filter(user_from=user, user_to__isnull=False).values('user_to_id'))
                | Q(user_id__in=trusted.filter(user_to=user).values('user_from_id'))
            )
        eligible = Q()
        if 'all' not in sources or checklist:
            eligible = Q(user_id__in=telegram.filter(groups__in=selected_groups).values('user_id'))
            if excluded_group_members is not None:
                eligible &= ~Q(user_id__in=excluded_group_members)
            if visitors is not None:
                eligible |= Q(user_id__in=visitors)
            if 'personal' in sources:
                eligible |= personal
                if profiles_only:
                    eligible |= Q(user_id=user.pk)
            if 'all' in sources:
                eligible = ~eligible
        if viewer_id is not None:
            eligible |= Q(user_id=viewer_id)
        if profiles_only:
            if require_viewer_point and not Profile.objects.filter(
                user=user, latitude__range=(-90, 90), longitude__range=(-180, 180),
            ).exists():
                return Profile.objects.none()
            profiles = Profile.objects.filter(eligible)
            if not require_profile_point:
                return profiles.filter(owner__isnull=True).exclude(user_id__in=hidden_ids)
            return self.visible_points(profiles, hidden_ids, viewer_id)
        response = self.dataset(request, eligible, points_only=scope not in (None, 'source'), viewer_id=viewer_id)
        if 'nodes' in response.data:
            if launch_group_chat_id is not None:
                response.data['launch_group_chat_id'] = str(launch_group_chat_id)
            watch_groups = groups if 'all' in sources or (checklist and 'mine' in sources) else selected_groups
            response.data['chat_ids'] = [str(chat_id) for chat_id in watch_groups.values_list('chat_id', flat=True)]
            if not checklist:
                located_profiles = self.visible_points(Profile.objects.all(), hidden_ids)
                memberships = telegram.filter(user_id__in=located_profiles.values('user_id')).values('groups')
                listed_groups = member_groups.filter(pk__in=memberships)
            response.data['groups'] = [dict(chat_id=str(chat_id), title=title) for chat_id, title in
                                       listed_groups.order_by('title', 'pk')
                                       .values_list('chat_id', 'title')]
            if checklist and not response.data['nodes']:
                response.data['option_counts'] = dict.fromkeys(
                    ('all', 'personal', 'mine', *(group['chat_id'] for group in response.data['groups'])), 0,
                )
            elif checklist:
                countable = self.visible_points(Profile.objects.all(), hidden_ids, viewer_id)
                mine = Q(user_id__in=telegram.filter(groups__in=member_groups).values('user_id'))
                option_counts = countable.aggregate(
                    all=Count('user_id', distinct=True),
                    personal=Count('user_id', distinct=True, filter=personal),
                    mine=Count('user_id', distinct=True, filter=mine),
                )
                group_counts = (
                    telegram.filter(user_id__in=countable.values('user_id'), groups__in=listed_groups)
                    .order_by().values('groups__chat_id').annotate(count=Count('user_id', distinct=True))
                    .values_list('groups__chat_id', 'count')
                )
                option_counts.update((str(chat_id), count) for chat_id, count in group_counts)
                response.data['option_counts'] = option_counts
        return response

    def source(self, user, params, groups, checklist_groups, members_only=False):
        chat_id = params.get('chat_id', '')
        instance = params.get('chat_instance')
        if type(chat_id) is int:
            chat_id = str(chat_id)
        if not isinstance(chat_id, str) or (instance is not None and not isinstance(instance, str)):
            return None, None, Response({'detail': 'Invalid source.'}, status=400)
        visitors = None
        if instance:
            visit = get_visitors(instance, user.pk, chat_id or None, include_source=True)
            if visit is None:
                return None, None, Response({'detail': 'Group map context required.'}, status=403)
            visitors, signed_chat_id = visit
            if members_only:
                visitors = Oauth.objects.filter(
                    provider=Oauth.PROVIDER_TELEGRAM, user_id__in=visitors,
                    groups__chat_id=signed_chat_id, groups__type__in=('group', 'supergroup'),
                ).values('user_id') if visitors is not None and signed_chat_id else None
            if not chat_id:
                if checklist_groups is None or not signed_chat_id:
                    return groups.none(), visitors, None
                return checklist_groups.filter(chat_id=signed_chat_id), visitors, None
        if not re.fullmatch(r'-?\d{1,19}', chat_id) or not -(2**63) <= int(chat_id) < 2**63:
            return None, None, Response({'detail': 'Invalid chat_id.'}, status=400)
        try:
            group = TgGroup.objects.get(chat_id=int(chat_id))
        except (TgGroup.DoesNotExist, OverflowError):
            return None, None, Response({'detail': 'Not found.'}, status=404)
        selected_groups = groups.filter(pk=group.pk)
        if not selected_groups.exists():
            return None, None, Response({'detail': 'Group membership required.'}, status=403)
        return selected_groups, visitors, None

    @staticmethod
    def visible_points(profiles, hidden_ids, viewer_id=None):
        visible = Q(owner__isnull=True) & ~Q(user_id__in=hidden_ids)
        if viewer_id is not None:
            visible |= Q(user_id=viewer_id)
        return profiles.filter(visible, latitude__range=(-90, 90), longitude__range=(-180, 180))

    def dataset(self, request, eligible, points_only=False, viewer_id=None):
        hidden_ids = self.rental_mistrust_owner_ids(request.user)
        profiles = Profile.objects.filter(eligible).distinct()
        profile_uuid = request.query_params.get('profile_uuid')
        if points_only:
            profiles = self.visible_points(profiles, hidden_ids, viewer_id)
        else:
            profiles = profiles.exclude(user_id__in=hidden_ids)
        if profile_uuid:
            return self.profile_card(request, profiles.exclude(user_id__in=hidden_ids), profile_uuid)
        if not Profile.objects.filter(
            user=request.user, latitude__range=(-90, 90), longitude__range=(-180, 180),
        ).exists():
            return Response({'nodes': [], 'links': []})
        profiles = list(profiles.select_related('user'))
        ids = [profile.user_id for profile in profiles]
        nodes = []
        for profile in profiles:
            graph_node = profile.data_dict(request, fmt='3d-force-graph')
            node = graph_node if not points_only else {
                key: graph_node[key] for key in ('id', 'uuid', 'first_name', 'title', 'photo', 'icon') if key in graph_node
            }
            lat, lng = profile.latitude, profile.longitude
            if ((profile.user_id == viewer_id or profile.user_id not in hidden_ids)
                    and lat is not None and lng is not None and math.isfinite(lat) and math.isfinite(lng)
                    and -90 <= lat <= 90 and -180 <= lng <= 180):
                node.update(latitude=lat, longitude=lng)
            else:
                node.update(latitude=None, longitude=None)
            nodes.append(node)
        if points_only and request.query_params.get('filters') != '1':
            return Response({'nodes': nodes, 'links': []})
        links = CurrentState.objects.filter(
            user_from_id__in=ids, user_to_id__in=ids, is_reverse=False,
            attitude__in=(CurrentState.TRUST, CurrentState.MISTRUST),
        ).values('user_from_id', 'user_to_id', 'attitude', 'thanks_count')
        return Response({'nodes': nodes, 'links': [
            dict(source=link['user_from_id'], target=link['user_to_id'], attitude=link['attitude'],
                 thanks_count=link['thanks_count']) for link in links
        ]})

    def profile_card(self, request, profiles, profile_uuid):
        try:
            profile_uuid = UUID(profile_uuid)
        except ValueError:
            return Response({'detail': 'Invalid profile_uuid.'}, status=400)
        profile = profiles.select_related('user').filter(uuid=profile_uuid).first()
        if profile is None:
            return Response({'detail': 'Not found.'}, status=404)

        telegram = Oauth.objects.filter(provider=Oauth.PROVIDER_TELEGRAM)
        common = TgGroup.objects.filter(
            pk__in=telegram.filter(user=request.user).values('groups'),
            type__in=('group', 'supergroup'),
        ).filter(pk__in=telegram.filter(user_id=profile.user_id).values('groups')).order_by('title', 'pk')
        names = dict(telegram.filter(uid__in=[str(group.chat_id) for group in common]).values_list('uid', 'username'))
        common_groups = []
        for group in common:
            username = names.get(str(group.chat_id)) or ''
            url = f'https://t.me/{username}' if re.fullmatch(r'[A-Za-z0-9_]+', username) else None
            channel_id = -group.chat_id - 10**12
            if url is None and group.type == 'supergroup' and channel_id > 0 and group.pin_message_id and group.pin_message_id > 0:
                url = f'https://t.me/c/{channel_id}/{group.pin_message_id}'
            common_groups.append({'title': group.title, 'url': url})

        attitude = CurrentState.objects.filter(
            user_from=request.user, user_to_id=profile.user_id, is_reverse=False,
        ).values_list('attitude', flat=True).first()
        defer_bot_link = request.query_params.get('defer_bot_link') == '1' and not settings.TELEGRAM_BOT_USERNAME
        return Response(dict(
            id=profile.user_id,
            uuid=profile.uuid,
            first_name=profile.user.first_name,
            photo=profile.choose_photo(request),
            common_groups=common_groups,
            attitude=attitude,
            bot_profile_url=None if defer_bot_link else TelegramApiMixin().get_deeplink(profile.user) or None,
            bot_profile_start=profile.user.username if defer_bot_link else None,
        ))


class ServiceMapAPI(RentalVisibilityMixin, APIView):
    permission_classes = (IsAuthenticated,)
    page_size = 50
    sid_pattern = re.compile(r'^[A-Za-z0-9]{10}$')

    def bounds(self, params):
        names = ('south', 'west', 'north', 'east')
        present = [name in params for name in names]
        if not any(present):
            return None
        if not all(present):
            return False
        try:
            south, west, north, east = (float(params[name]) for name in names)
        except (TypeError, ValueError):
            return False
        if not all(map(math.isfinite, (south, west, north, east))):
            return False
        if not (-90 <= south <= 90 and -90 <= north <= 90 and south <= north
                and -180 <= west <= 180 and -180 <= east <= 180):
            return False
        return south, west, north, east

    @staticmethod
    def serialize(offer, request):
        photo_url = next((item['thumbnail_url'] for item in offer.rental_media(
            request, viewer_user=request.user
        ) if item['file_type'] == 'photo' and item['thumbnail_url']), '')
        return dict(
            offer_sid=offer.offer_sid,
            title=offer.title,
            advance_amount=str(offer.advance_amount) if offer.advance_amount is not None else '',
            address=offer.address or '',
            latitude=offer.latitude,
            longitude=offer.longitude,
            photo_url=photo_url,
        )

    def get(self, request):
        selected_sid = request.query_params.get('offer_sid')
        has_selected_sid = 'offer_sid' in request.query_params
        if has_selected_sid and not self.sid_pattern.fullmatch(selected_sid or ''):
            return Response({'detail': 'Invalid offer_sid.'}, status=400)
        try:
            page = int(request.query_params.get('page', '0'))
            if page < 0 or (page + 1) * self.page_size > 2**63 - 1:
                raise ValueError
        except (TypeError, ValueError):
            return Response({'detail': 'Invalid page.'}, status=400)
        bounds = self.bounds(request.query_params)
        if bounds is False:
            return Response({'detail': 'Invalid bounds.'}, status=400)

        group_chat_id = request.query_params.get('group_chat_id')
        offers, _ = self.rental_offer_queryset(request, kind=RentalOffer.KIND_SERVICE)
        if group_chat_id is not None:
            if not re.fullmatch(r'-?\d{1,19}', group_chat_id) or not -(2**63) <= int(group_chat_id) < 2**63:
                return Response({'detail': 'Invalid group_chat_id.'}, status=400)
            if not Oauth.objects.filter(user=request.user, provider=Oauth.PROVIDER_TELEGRAM,
                                        groups__chat_id=int(group_chat_id)).exists():
                return Response({'detail': 'Group membership required.'}, status=403)
            rentals, _ = self.rental_offer_queryset(request, kind=RentalOffer.KIND_RENTAL)
            offers = (offers | rentals).filter(
                owner__oauth__provider=Oauth.PROVIDER_TELEGRAM, owner__oauth__groups__chat_id=int(group_chat_id),
            ).distinct()
        selected = None
        if has_selected_sid:
            offer = offers.filter(offer_sid=selected_sid).first()
            if not offer:
                return Response({'detail': 'Not found.'}, status=404)
            if (offer.latitude is None or offer.longitude is None
                    or not math.isfinite(offer.latitude) or not math.isfinite(offer.longitude)
                    or not -90 <= offer.latitude <= 90 or not -180 <= offer.longitude <= 180):
                selected = self.serialize(offer, request)
                selected.update(latitude=None, longitude=None, location_missing=True)
            else:
                selected = self.serialize(offer, request)

        offers = offers.filter(
            latitude__gte=-90, latitude__lte=90,
            longitude__gte=-180, longitude__lte=180,
        )
        if bounds:
            south, west, north, east = bounds
            longitude = (
                Q(longitude__gte=west) | Q(longitude__lte=east)
                if west > east else Q(longitude__gte=west, longitude__lte=east)
            )
            offers = offers.filter(latitude__gte=south, latitude__lte=north).filter(longitude)
        offers = offers.order_by('pk')
        start = page * self.page_size
        end = start + self.page_size
        total = offers.count()
        page_offers = list(offers[start:end])
        grouped = {}
        if group_chat_id is not None:
            members = set(Oauth.objects.filter(
                provider=Oauth.PROVIDER_TELEGRAM, groups__chat_id=int(group_chat_id),
            ).values_list('user_id', flat=True))
            members -= self.rental_mistrust_owner_ids(request.user)
            offer_ids = [offer.pk for offer in page_offers]
            interested = set(GroupOfferInterest.objects.filter(
                group__chat_id=int(group_chat_id), offer_id__in=offer_ids, user_id__in=members,
            ).values_list('offer_id', 'user_id'))
            booked = set(ServiceBooking.objects.filter(
                offer_id__in=offer_ids, status='confirmed', requester_id__in=members,
            ).values_list('offer_id', 'requester_id'))
            booked.update(RentalReservationIntent.objects.filter(
                offer_id__in=offer_ids, status=RentalReservationIntent.STATUS_CONFIRMED, requester_id__in=members,
            ).values_list('offer_id', 'requester_id'))
            user_ids = {uid for _, uid in interested | booked} | {offer.owner_id for offer in page_offers}
            profiles = {profile.user_id: profile for profile in Profile.objects.filter(
                user_id__in=user_ids).select_related('user')}
            trust = list(CurrentState.objects.filter(
                user_from_id__in=user_ids, user_to_id__in=user_ids, attitude=CurrentState.TRUST, is_reverse=False,
            ).values_list('user_from_id', 'user_to_id'))
            def person(user):
                profile = profiles.get(user.pk)
                return dict(user_id=user.pk, name=user.get_full_name() or user.username, username=user.username,
                            photo_url=profile.choose_thumb(request, put_default_avatar=True) if profile else '',
                            is_self=user.pk == request.user.pk)
            bot = getattr(settings, 'TELEGRAM_BOT_USERNAME', None)
            for offer in page_offers:
                ids = {uid for oid, uid in interested | booked if oid == offer.pk}
                participants = []
                for uid in sorted(ids):
                    if uid not in profiles:
                        continue
                    row = person(profiles[uid].user)
                    row.update(interested=(offer.pk, uid) in interested, booked=(offer.pk, uid) in booked,
                               is_self=uid == request.user.pk)
                    participants.append(row)
                linked_ids = ids | {offer.owner_id}
                links = [dict(source=a, target=b) for a, b in trust if a in linked_ids and b in linked_ids]
                start = ('svc-' + offer.offer_sid if offer.kind == RentalOffer.KIND_SERVICE
                         else 'rent-' + str(offer.uuid))
                grouped[offer.pk] = dict(kind=offer.kind, uuid=str(offer.uuid), author=person(offer.owner),
                                         participants=participants, links=links,
                                         booking_url=f'https://t.me/{bot}?start={start}' if bot else '')
        rows = []
        for offer in page_offers:
            row = self.serialize(offer, request)
            row.update(grouped.get(offer.pk, {}))
            rows.append(row)
        return Response(dict(
            offers=rows,
            selected_offer=selected,
            page=page,
            next_page=page + 1 if total > end else None,
        ))


class ServiceOfferSendAPI(RentalVisibilityMixin, TelegramApiMixin, APIView):
    permission_classes = (IsAuthenticated,)
    sid_pattern = ServiceMapAPI.sid_pattern

    def post(self, request):
        if not isinstance(request.data, dict):
            return Response({'detail': 'Invalid request.'}, status=400)
        sid = request.data.get('offer_sid')
        if not isinstance(sid, str) or not self.sid_pattern.fullmatch(sid):
            return Response({'detail': 'Invalid offer_sid.'}, status=400)
        offers, _ = self.rental_offer_queryset(request, kind=RentalOffer.KIND_SERVICE)
        offer = offers.filter(offer_sid=sid).first()
        if not offer:
            return Response({'detail': 'Not found.'}, status=404)
        if not Oauth.objects.filter(user=request.user, provider=Oauth.PROVIDER_TELEGRAM, uid__gt='').exists():
            return Response({'detail': 'Откройте Telegram и войдите в аккаунт, чтобы получить предложение.'}, status=400)

        from html import escape
        title = escape((offer.title or 'Новое предложение')[:255])
        advance = escape(str(offer.advance_amount) if offer.advance_amount is not None else 'не указан')
        description = escape((offer.description_text or '')[:1000])
        message = f'<b>{title}</b>\nАванс: {advance} ₽'
        if description:
            message += f'\n{description}'
        try:
            sent = self.send_to_telegram(message, user=request.user, options={
                'reply_markup': {'inline_keyboard': [[{
                    'text': 'Открыть предложение', 'callback_data': f'svc:open:{sid}',
                }]]},
            })
        except Exception:
            sent = False
        if not sent:
            return Response({'detail': 'Не удалось отправить предложение. Попробуйте ещё раз.'}, status=502)
        return Response({'sent': True})


class ServiceParticipantsAPI(APIView):
    permission_classes = (IsAuthenticated,)
    sid_pattern = re.compile(r'^[A-Za-z0-9]{10}$')

    @staticmethod
    def offer(sid):
        if not isinstance(sid, str) or not ServiceParticipantsAPI.sid_pattern.fullmatch(sid):
            return None, Response({'detail': 'Invalid offer_sid.'}, status=400)
        offer = RentalOffer.objects.filter(kind=RentalOffer.KIND_SERVICE, offer_sid=sid).first()
        if not offer:
            return None, Response({'detail': 'Not found.'}, status=404)
        return offer, None

    @staticmethod
    def point(booking):
        if not booking or booking.meeting_latitude is None or booking.meeting_longitude is None:
            return None
        latitude, longitude = booking.meeting_latitude, booking.meeting_longitude
        if (not math.isfinite(latitude) or not math.isfinite(longitude)
                or not -90 <= latitude <= 90 or not -180 <= longitude <= 180):
            return None
        return dict(latitude=latitude, longitude=longitude)

    @staticmethod
    def offer_data(offer, request):
        photo_url = next((item['thumbnail_url'] for item in offer.rental_media(
            request, viewer_user=request.user
        ) if item['file_type'] == 'photo' and item['thumbnail_url']), '')
        latitude, longitude = offer.latitude, offer.longitude
        if (latitude is None or longitude is None or not math.isfinite(latitude) or not math.isfinite(longitude)
                or not -90 <= latitude <= 90 or not -180 <= longitude <= 180):
            latitude = longitude = None
        return dict(offer_sid=offer.offer_sid, title=offer.title, address=offer.address or '',
                    advance_amount=str(offer.advance_amount) if offer.advance_amount is not None else '',
                    latitude=latitude, longitude=longitude, photo_url=photo_url)

    def get(self, request):
        offer, error = self.offer(request.query_params.get('offer_sid'))
        if error:
            return error
        bookings = list(ServiceBooking.objects.filter(
            offer=offer, status='confirmed').select_related('requester', 'requester__profile').order_by('pk'))
        viewer_booking = next((booking for booking in bookings if booking.requester_id == request.user.pk), None)
        viewer_is_executor = offer.owner_id == request.user.pk
        if not viewer_is_executor and not viewer_booking:
            return Response({'detail': 'Not a confirmed participant.'}, status=403)
        viewer_has_point = self.point(viewer_booking) is not None
        show_points = viewer_is_executor or viewer_has_point
        booking_by_user = {booking.requester_id: booking for booking in bookings}
        users = [offer.owner] + [booking.requester for booking in bookings if booking.requester_id != offer.owner_id]
        user_ids = {user.pk for user in users}
        participants = []
        for user in users:
            point = self.point(booking_by_user.get(user.pk)) if show_points else None
            node = dict(
                id=user.pk,
                uuid=str(user.profile.uuid),
                first_name=user.first_name or 'Профиль',
                photo=user.profile.choose_thumb(request, put_default_avatar=True),
                gender=user.profile.gender or '',
                is_executor=user.pk == offer.owner_id,
                is_viewer=user.pk == request.user.pk,
            )
            if point:
                node['meeting_point'] = point
            participants.append(node)
        links = [
            dict(source=state.user_from_id, target=state.user_to_id, attitude=state.attitude)
            for state in CurrentState.objects.filter(
                is_reverse=False,
                attitude__in=[value for value, _ in CurrentState.ATTITUDES],
                user_from_id__in=user_ids,
                user_to_id__in=user_ids,
            ).exclude(user_to_id__isnull=True).order_by('pk')
        ]
        return Response(dict(
            offer=self.offer_data(offer, request),
            participants=participants,
            links=links,
            viewer_is_executor=viewer_is_executor,
            viewer_has_point=viewer_has_point,
        ))


class ServiceParticipantPointAPI(ServiceParticipantsAPI):
    @staticmethod
    def coordinates(data):
        latitude, longitude = data.get('latitude'), data.get('longitude')
        if (isinstance(latitude, bool) or isinstance(longitude, bool)
                or not isinstance(latitude, (int, float)) or not isinstance(longitude, (int, float))):
            return None
        if not -90 <= latitude <= 90 or not -180 <= longitude <= 180:
            return None
        try:
            latitude, longitude = float(latitude), float(longitude)
        except OverflowError:
            return None
        if not math.isfinite(latitude) or not math.isfinite(longitude):
            return None
        return latitude, longitude

    def update(self, request, point):
        offer, error = self.offer(request.data.get('offer_sid'))
        if error:
            return error
        booking = ServiceBooking.objects.select_for_update().filter(
            offer=offer, requester=request.user, status='confirmed').first()
        if not booking:
            return Response({'detail': 'A current confirmed booking is required.'}, status=403)
        booking.meeting_latitude = point[0] if point else None
        booking.meeting_longitude = point[1] if point else None
        booking.save(update_fields=('meeting_latitude', 'meeting_longitude'))
        return Response(dict(offer_sid=offer.offer_sid,
                            point=dict(latitude=point[0], longitude=point[1]) if point else None))

    @transaction.atomic
    def put(self, request):
        point = self.coordinates(request.data)
        if point is None:
            return Response({'detail': 'A finite latitude/longitude pair is required.'}, status=400)
        return self.update(request, point)

    @transaction.atomic
    def delete(self, request):
        return self.update(request, None)
