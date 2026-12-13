from datetime import datetime, timedelta
from math import asin, cos, radians, sin, sqrt

from .dating_round import DatingActionError


GENDERS = {'female', 'male', 'other'}
BOOLEAN_SETTINGS = ('show_portrait', 'show_trust', 'adult_confirmed', 'expanded')
DEFAULT_SETTINGS = {
    'age': None, 'pseudonym': '', 'gender': '', 'looking_for': [],
    'departure_latitude': None, 'departure_longitude': None, 'radius_km': 5,
    'availability': [],
    **dict.fromkeys(BOOLEAN_SETTINGS, False),
}


def complete(settings):
    return bool(
        settings.get('adult_confirmed') and settings.get('age')
        and settings.get('pseudonym') and settings.get('gender') and settings.get('looking_for')
    )


def update_settings(current, changes):
    updated = {**DEFAULT_SETTINGS, **current}
    for field in BOOLEAN_SETTINGS:
        if field in changes:
            if not isinstance(changes[field], bool):
                raise DatingActionError(f'Invalid {field}.')
            updated[field] = changes[field]
    if 'age' in changes:
        age = changes['age']
        if age is not None and (type(age) is not int or not 18 <= age <= 120):
            raise DatingActionError('Dating age must be between 18 and 120.')
        updated['age'] = age
    if 'pseudonym' in changes:
        alias = changes['pseudonym']
        if not isinstance(alias, str) or len(alias.strip()) > 60:
            raise DatingActionError('Invalid pseudonym.')
        updated['pseudonym'] = alias.strip()
    if 'gender' in changes:
        gender = changes['gender']
        if not isinstance(gender, str) or (gender and gender not in GENDERS):
            raise DatingActionError('Invalid gender.')
        updated['gender'] = gender
    if 'looking_for' in changes:
        looking_for = changes['looking_for']
        if not isinstance(looking_for, list) or any(
            not isinstance(gender, str) or gender not in GENDERS for gender in looking_for
        ):
            raise DatingActionError('Invalid looking_for.')
        updated['looking_for'] = list(dict.fromkeys(looking_for))
    if 'radius_km' in changes:
        radius = changes['radius_km']
        if type(radius) is not int or radius not in (2, 5, 10):
            raise DatingActionError('Choose a radius of 2, 5 or 10 km.')
        updated['radius_km'] = radius
    for field, limit in (('departure_latitude', 90), ('departure_longitude', 180)):
        if field in changes:
            coordinate = changes[field]
            if coordinate is not None and (type(coordinate) not in (float, int) or not -limit <= coordinate <= limit):
                raise DatingActionError('Invalid departure point.')
            updated[field] = coordinate
    if (updated['departure_latitude'] is None) != (updated['departure_longitude'] is None):
        raise DatingActionError('Both departure coordinates are required.')
    if 'availability' in changes:
        updated['availability'] = normalize_availability(changes['availability'])
    return updated


def normalize_availability(value):
    if not isinstance(value, list) or len(value) > 8:
        raise DatingActionError('Provide up to eight availability intervals.')
    intervals = []
    for interval in value:
        try:
            start = datetime.fromisoformat(interval['start'].replace('Z', '+00:00'))
            end = datetime.fromisoformat(interval['end'].replace('Z', '+00:00'))
            if start.utcoffset() is None or end.utcoffset() is None:
                raise ValueError()
            if not timedelta(minutes=30) <= end - start <= timedelta(days=1):
                raise ValueError()
        except (AttributeError, KeyError, TypeError, ValueError) as error:
            raise DatingActionError('Provide a time zone and at least 30 minutes per interval.') from error
        intervals.append({'start': start.isoformat(), 'end': end.isoformat()})
    return intervals


def distance_km(first, second):
    latitude, longitude = map(radians, first)
    other_latitude, other_longitude = map(radians, second)
    haversine = sin((other_latitude - latitude) / 2) ** 2 + (
        cos(latitude) * cos(other_latitude) * sin((other_longitude - longitude) / 2) ** 2
    )
    return 12742 * asin(min(1, sqrt(haversine)))
