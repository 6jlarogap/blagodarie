import re
from datetime import datetime, time, timedelta, timezone
from functools import lru_cache
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.utils import timezone as django_timezone
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import EveningPoint, Oauth, TgGroup
from .service_maps import ServiceParticipantPointAPI


@lru_cache(maxsize=1)
def timezone_finder():
    from timezonefinder import TimezoneFinder
    return TimezoneFinder()


def expiration(now, zone_name):
    zone = ZoneInfo(zone_name)
    tomorrow = now.astimezone(zone).date() + timedelta(days=1)
    return datetime.combine(tomorrow, time.min, tzinfo=zone).astimezone(timezone.utc)


def point_data(point, viewer):
    return {
        'user_id': point.user_id,
        'is_self': point.user_id == viewer.pk,
        'name': point.user.get_full_name() or point.user.username,
        'username': point.user.username,
        'latitude': point.latitude,
        'longitude': point.longitude,
        'timezone': point.timezone,
        'expires_at': point.expires_at.isoformat(),
        'label': point.label,
    }


class EveningAPI(APIView):
    permission_classes = (IsAuthenticated,)

    def group(self, request):
        chat_id = str(request.query_params.get('chat_id', '') if request.method == 'GET'
                      else request.data.get('chat_id', ''))
        if not re.fullmatch(r'-?\d{1,19}', chat_id) or not -(2**63) <= int(chat_id) < 2**63:
            return None, Response({'detail': 'Invalid chat_id.'}, status=400)
        group = TgGroup.objects.filter(chat_id=int(chat_id)).first()
        if not group:
            return None, Response({'detail': 'Not found.'}, status=404)
        if not Oauth.objects.filter(user=request.user, provider=Oauth.PROVIDER_TELEGRAM, groups=group).exists():
            return None, Response({'detail': 'Group membership required.'}, status=403)
        return group, None

    def get(self, request):
        group, error = self.group(request)
        if error is not None:
            return error
        now = django_timezone.now()
        points = EveningPoint.objects.filter(
            group=group, expires_at__gt=now, user__oauth__provider=Oauth.PROVIDER_TELEGRAM,
            user__oauth__groups=group,
        ).select_related('user').distinct()
        return Response({'server_time': now.isoformat(), 'points': [point_data(point, request.user) for point in points]})

    def put(self, request):
        group, error = self.group(request)
        if error is not None:
            return error
        coordinates = ServiceParticipantPointAPI.coordinates(request.data)
        label = request.data.get('label', '')
        if coordinates is None or not isinstance(label, str) or len(label) > 160:
            return Response({'detail': 'Invalid coordinates or label.'}, status=400)
        try:
            zone_name = timezone_finder().timezone_at(lat=coordinates[0], lng=coordinates[1])
        except ImportError:
            return Response({'detail': 'Timezone lookup unavailable.'}, status=503)
        if not zone_name:
            return Response({'detail': 'Timezone could not be determined.'}, status=422)
        try:
            expires_at = expiration(django_timezone.now(), zone_name)
        except ZoneInfoNotFoundError:
            return Response({'detail': 'Timezone could not be determined.'}, status=422)
        point, _ = EveningPoint.objects.update_or_create(group=group, user=request.user, defaults={
            'latitude': coordinates[0], 'longitude': coordinates[1], 'timezone': zone_name,
            'expires_at': expires_at, 'label': label,
        })
        return Response(point_data(point, request.user))

    def delete(self, request):
        group, error = self.group(request)
        if error is not None:
            return error
        EveningPoint.objects.filter(group=group, user=request.user).delete()
        return Response(status=204)
