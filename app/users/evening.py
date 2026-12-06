import re
from datetime import datetime, time, timedelta, timezone
from functools import lru_cache
from zoneinfo import ZoneInfo

from django.utils import timezone as django_timezone
from django.db.models import Q
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import EveningPoint, GroupOfferInterest, Oauth, Profile, RentalOffer, TgGroup
from .service_maps import ServiceMapAPI, ServiceParticipantPointAPI
from .views import ApiAuthTelegram, RentalVisibilityMixin


@lru_cache(maxsize=1)
def timezone_finder():
    from timezonefinder import TimezoneFinder
    return TimezoneFinder()


def expiration(now, zone_name):
    zone = ZoneInfo(zone_name)
    tomorrow = now.astimezone(zone).date() + timedelta(days=1)
    return datetime.combine(tomorrow, time.min, tzinfo=zone).astimezone(timezone.utc)


def point_data(point, request):
    viewer = request.user
    try:
        photo = point.user.profile.choose_thumb(request, put_default_avatar=True)
    except Profile.DoesNotExist:
        photo = ''
    return {
        'user_id': point.user_id,
        'photo_url': photo,
        'is_self': point.user_id == viewer.pk,
        'name': point.user.get_full_name() or point.user.username,
        'username': point.user.username,
        'latitude': point.latitude,
        'longitude': point.longitude,
        'timezone': point.timezone,
        'expires_at': point.expires_at.isoformat() if point.expires_at else None,
        'label': point.label,
    }


class EveningAPI(RentalVisibilityMixin, APIView):
    permission_classes = (IsAuthenticated,)

    def group(self, request, user=None):
        chat_id = str(request.query_params.get('chat_id', '') if request.method == 'GET'
                      else request.data.get('chat_id', ''))
        if not re.fullmatch(r'-?\d{1,19}', chat_id) or not -(2**63) <= int(chat_id) < 2**63:
            return None, Response({'detail': 'Invalid chat_id.'}, status=400)
        group = TgGroup.objects.filter(chat_id=int(chat_id)).first()
        if not group:
            return None, Response({'detail': 'Not found.'}, status=404)
        oauth = Oauth.objects.filter(user=user or request.user, provider=Oauth.PROVIDER_TELEGRAM).first()
        if not oauth or not oauth.groups.filter(pk=group.pk).exists():
            if oauth:
                ApiAuthTelegram.record_group_membership(oauth, group.chat_id)
            if not oauth or not oauth.groups.filter(pk=group.pk).exists():
                return None, Response({'detail': 'Group membership required.'}, status=403)
        return group, None

    def get(self, request):
        group, error = self.group(request)
        if error is not None:
            return error
        now = django_timezone.now()
        points = EveningPoint.objects.filter(
            Q(expires_at__isnull=True) | Q(expires_at__gt=now),
            group=group, user__oauth__provider=Oauth.PROVIDER_TELEGRAM,
            user__oauth__groups=group,
        ).exclude(user_id__in=self.rental_mistrust_owner_ids(request.user)).select_related('user', 'user__profile').distinct()
        return Response({'server_time': now.isoformat(), 'points': [point_data(point, request) for point in points]})

    def put(self, request):
        group, error = self.group(request)
        if error is not None:
            return error
        sid = request.data.get('offer_sid')
        if sid is not None:
            if not isinstance(sid, str) or not ServiceMapAPI.sid_pattern.fullmatch(sid):
                return Response({'detail': 'Invalid offer_sid.'}, status=400)
            api = ServiceMapAPI()
            services, _ = api.rental_offer_queryset(request, kind=RentalOffer.KIND_SERVICE)
            rentals, _ = api.rental_offer_queryset(request, kind=RentalOffer.KIND_RENTAL)
            offer = (services | rentals).filter(offer_sid=sid, owner__oauth__provider=Oauth.PROVIDER_TELEGRAM,
                                                owner__oauth__groups=group).first()
            if not offer:
                return Response({'detail': 'Not found.'}, status=404)
            GroupOfferInterest.objects.get_or_create(group=group, user=request.user, offer=offer)
            return Response({'offer_sid': sid})
        coordinates = ServiceParticipantPointAPI.coordinates(request.data)
        label = request.data.get('label', '')
        if coordinates is None or not isinstance(label, str) or len(label) > 160:
            return Response({'detail': 'Invalid coordinates or label.'}, status=400)
        point, _ = EveningPoint.objects.update_or_create(group=group, user=request.user, defaults={
            'latitude': coordinates[0], 'longitude': coordinates[1], 'timezone': '',
            'expires_at': None, 'label': label,
        })
        return Response(point_data(point, request))

    def delete(self, request):
        group, error = self.group(request)
        if error is not None:
            return error
        sid = request.data.get('offer_sid')
        if sid is not None:
            if not isinstance(sid, str) or not ServiceMapAPI.sid_pattern.fullmatch(sid):
                return Response({'detail': 'Invalid offer_sid.'}, status=400)
            GroupOfferInterest.objects.filter(group=group, user=request.user, offer__offer_sid=sid).delete()
        else:
            EveningPoint.objects.filter(group=group, user=request.user).delete()
        return Response(status=204)
