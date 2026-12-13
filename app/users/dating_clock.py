from django.conf import settings
from django.utils import timezone


def aware_time(value):
    return timezone.make_aware(value) if timezone.is_naive(value) else value


def local_date(value=None):
    return timezone.localdate(aware_time(value if value is not None else timezone.now()))


def database_time(value):
    return timezone.make_naive(value) if not settings.USE_TZ and timezone.is_aware(value) else value
