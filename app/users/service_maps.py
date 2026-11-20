import math
import re

from django.db import transaction
from django.db.models import Q
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from contact.models import CurrentState
from .models import Offer, Oauth, Profile, RentalOffer, ServiceBooking, TelegramApiMixin, TgGroup
from .views import RentalVisibilityMixin


class GroupMapAPI(APIView):
    permission_classes = (IsAuthenticated,)

    def get(self, request):
        chat_id = request.query_params.get('chat_id', '')
        if not re.fullmatch(r'-?\d{1,19}', chat_id):
            return Response({'detail': 'Invalid chat_id.'}, status=400)
        if not -(2**63) <= int(chat_id) < 2**63:
            return Response({'detail': 'Invalid chat_id.'}, status=400)
        try:
            group = TgGroup.objects.get(chat_id=int(chat_id))
        except (TgGroup.DoesNotExist, OverflowError):
            return Response({'detail': 'Not found.'}, status=404)
        profiles = list(Profile.objects.filter(
            user__oauth__provider=Oauth.PROVIDER_TELEGRAM, user__oauth__groups=group,
        ).select_related('user').distinct())
        ids = [profile.user_id for profile in profiles]
        nodes = []
        for profile in profiles:
            node = profile.data_dict(request, fmt='3d-force-graph')
            lat, lng = profile.latitude, profile.longitude
            if (lat is not None and lng is not None and math.isfinite(lat) and math.isfinite(lng)
                    and -90 <= lat <= 90 and -180 <= lng <= 180):
                node.update(latitude=lat, longitude=lng)
            else:
                node.update(latitude=None, longitude=None)
            nodes.append(node)
        links = CurrentState.objects.filter(
            user_from_id__in=ids, user_to_id__in=ids, attitude=CurrentState.TRUST, is_reverse=False,
        ).values('user_from_id', 'user_to_id', 'thanks_count')
        return Response({'nodes': nodes, 'links': [
            dict(source=link['user_from_id'], target=link['user_to_id'], attitude=CurrentState.TRUST,
                 thanks_count=link['thanks_count']) for link in links
        ]})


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
        legacy_offers = None
        if group_chat_id is not None:
            legacy_offers = Offer.objects.filter(
                closed_timestamp__isnull=True,
                owner__oauth__provider=Oauth.PROVIDER_TELEGRAM,
                owner__oauth__groups__chat_id=int(group_chat_id),
                latitude__gte=-90, latitude__lte=90,
                longitude__gte=-180, longitude__lte=180,
            ).distinct().order_by('pk')
            if bounds:
                legacy_offers = legacy_offers.filter(latitude__gte=south, latitude__lte=north).filter(longitude)
        def serialize_offer(offer):
            result = self.serialize(offer, request)
            if group_chat_id is not None:
                result.update(kind=offer.kind, uuid=str(offer.uuid))
            return result

        rows = [serialize_offer(offer) for offer in offers[start:end]]
        if legacy_offers is not None:
            rows.extend(dict(kind='offer', uuid=str(offer.uuid), title=offer.question,
                             latitude=offer.latitude, longitude=offer.longitude)
                        for offer in legacy_offers[max(0, start - total):max(0, end - total)])
            total += legacy_offers.count()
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
