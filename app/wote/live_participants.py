from django.http import JsonResponse

from users.models import Oauth, Profile
from users.service_maps import GroupMapAPI

from .live_models import LiveVote, LiveVoteRecordingConsent
from .live_views import error, event_endpoint


def participant_views(request, votes, telegram_id):
    telegram = Oauth.objects.filter(provider=Oauth.PROVIDER_TELEGRAM, user__is_active=True)
    viewer = telegram.select_related('user').filter(uid=str(telegram_id)).first()
    if not viewer:
        return {'map': [], 'sphere': []}
    viewer_profile = Profile.objects.filter(user=viewer.user, owner__isnull=True)
    if not viewer_profile.exists():
        return {'map': [], 'sphere': []}

    voter_ids = votes.order_by().values_list('telegram_id', flat=True).distinct()
    voter_users = telegram.filter(uid__in=[str(voter_id) for voter_id in voter_ids]).values('user_id')
    map_api = GroupMapAPI()
    visible = map_api.map_data(
        request, viewer.user, {'scope': 'custom', 'sources': 'mine,personal'},
        profiles_only=True, members_only=True,
        require_viewer_point=False, require_profile_point=False,
    ).filter(user_id__in=voter_users).order_by('user__first_name', 'user_id')
    points = (
        map_api.visible_points(visible, ())
        if map_api.visible_points(viewer_profile, ()).exists() else visible.none()
    )
    return {
        'sphere': [
            {'name': name or 'Участник'}
            for name in visible.values_list('user__first_name', flat=True)
        ],
        'map': [
            {'name': name or 'Участник', 'latitude': float(latitude), 'longitude': float(longitude)}
            for name, latitude, longitude in points.values_list('user__first_name', 'latitude', 'longitude')
        ],
    }


@event_endpoint
def participants(request, event, telegram_id, now):
    if request.method != 'GET':
        return error('method_not_allowed', 405)
    if not event.youtube_id or event.youtube_live:
        return error('recording_not_found', 404)

    consent = LiveVoteRecordingConsent.objects.filter(consent=True)
    if not consent.filter(telegram_id=telegram_id).exists():
        return error('recording_consent_required', 403)

    votes = LiveVote.objects.filter(
        event=event,
        recording_display_approved=True,
        telegram_id__in=consent.values('telegram_id'),
    )
    starts = request.GET.getlist('start')
    ends = request.GET.getlist('end')
    if starts or ends:
        if len(starts) != 1 or len(ends) != 1:
            return error('invalid_range')
        bounds = starts + ends
        if any(len(bound) > 10 or not bound.isascii() or not bound.isdecimal() for bound in bounds):
            return error('invalid_range')
        start, end = map(int, bounds)
        if not start <= end <= 2147483647:
            return error('invalid_range')
        votes = votes.filter(position_seconds__range=(start, end))

    return JsonResponse(participant_views(request, votes, telegram_id))
