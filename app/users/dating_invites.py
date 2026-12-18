from base64 import b64encode
from datetime import date, timedelta
from io import BytesIO
from math import floor, isfinite
from secrets import token_urlsafe
from urllib.parse import urlencode

from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import NotFound, ValidationError

from .dating_access import people_allow_each_other, visible_events
from .dating_clock import database_time, local_date
from .models import (
    DatingInvitation, DatingInvitationAcceptance, DatingInvitationView, DatingLobby, Profile,
    TelegramApiMixin,
)


INVITE_PREFIX = 'dating_'


def parse_invite_date(value):
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError) as error:
        raise ValidationError({'detail': 'Invalid invitation date.'}) from error


def get_invite(profile, date_value, *, current_lobby=False):
    import qrcode
    from qrcode.image.svg import SvgPathFillImage

    username = TelegramApiMixin().get_bot_username()
    if not username:
        raise ValidationError({'detail': 'The Telegram Mini App is unavailable.'})
    today = None if current_lobby else local_date()
    if not current_lobby and date_value is not None:
        requested_date = parse_invite_date(date_value)
        if not today <= requested_date <= today + timedelta(days=30):
            raise ValidationError({'detail': 'Choose an invitation date within the next 30 days.'})
    else:
        requested_date = None

    with transaction.atomic():
        invitations = DatingInvitation.objects.select_for_update().filter(inviter=profile)
        invitation = None
        if not current_lobby and requested_date is None:
            invitation = invitations.filter(date__gte=today).order_by('-selected_at', '-pk').first()
        if invitation is None:
            invitation, created = invitations.get_or_create(
                date=requested_date or today, defaults={'inviter': profile, 'token': token_urlsafe(24)},
            )
            if not created:
                invitation.save(update_fields=['selected_at'])

    start_param = INVITE_PREFIX + invitation.token
    query = urlencode({'start': start_param})
    url = f'https://t.me/{username.lstrip("@")}?' + query
    svg = BytesIO()
    qrcode.make(url, image_factory=SvgPathFillImage).save(svg)
    qr = 'data:image/svg+xml;base64,' + b64encode(svg.getvalue()).decode('ascii')
    result = {'url': url, 'start_param': start_param, 'qr': qr}
    if invitation.date is not None:
        result['date'] = str(invitation.date)
    return result


def revoke_invite(profile, date_value, *, current_lobby=False):
    if current_lobby:
        DatingInvitation.objects.filter(inviter=profile, date__isnull=True).delete()
        return
    selected_date = parse_invite_date(date_value) if date_value is not None else local_date()
    DatingInvitation.objects.filter(inviter=profile, date=selected_date).delete()


def valid_invite(invitation, recipient):
    if not invitation or invitation.inviter_id == recipient.pk:
        return False
    inviter = invitation.inviter
    return (
        (invitation.date is None or invitation.date >= local_date()) and inviter.owner_id is None
        and inviter.user_id is not None and inviter.user.is_active
        and people_allow_each_other(inviter.user, recipient.user)
    )


def inviter_area(profile, inviter):
    from .service_maps import GroupMapAPI

    map_api = GroupMapAPI()
    hidden = map_api.rental_mistrust_owner_ids(profile.user)
    visible = map_api.visible_points(Profile.objects.filter(pk=inviter.pk), hidden).first()
    if not visible:
        return None
    latitude, longitude = float(visible.latitude), float(visible.longitude)
    if not isfinite(latitude) or not isfinite(longitude):
        return None
    area = {'latitude': round((floor(min(latitude, 89.999999) * 20) + 0.5) / 20, 3),
            'longitude': round((floor(min(longitude, 179.999999) * 20) + 0.5) / 20, 3)}
    return None if area == {'latitude': latitude, 'longitude': longitude} else area


def current_lobby_preview(profile, eligible, invitation, accept):
    if accept:
        Profile.objects.select_for_update(no_key=True).get(pk=profile.pk)
        invitation = eligible.select_for_update(of=('self',)).first()
        if not valid_invite(invitation, profile):
            raise NotFound()
    acceptances = DatingInvitationAcceptance.objects.filter(recipient=profile, date__isnull=True)
    accepted = acceptances.filter(invite=invitation.token).exists()
    if accept and not accepted:
        pending = acceptances.filter(joined_at__isnull=True).first()
        previous = DatingInvitation.objects.filter(token=pending.invite).first() if pending else None
        if valid_invite(previous, profile):
            raise ValidationError({'detail': 'Another invitation is already pending.'})
        acceptances.update_or_create(
            recipient=profile, date=None, joined_at=None,
            defaults={'inviter': invitation.inviter, 'invite': invitation.token},
        )
        accepted = True
    inviter_settings = getattr(invitation.inviter, 'datingprofile', None)
    pseudonym = inviter_settings.settings.get('pseudonym') if inviter_settings else None
    return {'inviter': {'pseudonym': pseudonym or 'Участник', 'area': inviter_area(profile, invitation.inviter)}, 'accepted': accepted}


@transaction.atomic
def invitation_preview(profile, start_param, *, accept):
    if not start_param.startswith(INVITE_PREFIX) or len(start_param) != len(INVITE_PREFIX) + 32:
        raise NotFound()
    token = start_param[len(INVITE_PREFIX):]
    eligible = DatingInvitation.objects.select_related('inviter__user').filter(token=token)
    invitation = eligible.first()
    if not valid_invite(invitation, profile):
        raise NotFound()
    invite_date = invitation.date
    if invite_date is None:
        preview = current_lobby_preview(profile, eligible, invitation, accept)
        DatingInvitationView.objects.get_or_create(invite=token, recipient=profile)
        return preview
    if accept:
        lobby, _ = DatingLobby.objects.select_for_update().get_or_create(date=invite_date)
        invitation = eligible.select_for_update(of=('self',)).first()
        if not valid_invite(invitation, profile):
            raise NotFound()
    accepted = DatingInvitationAcceptance.objects.filter(recipient=profile, date=invite_date).first()
    if accept and (not accepted or accepted.invite != token):
        joined = lobby.state.get('people', {}).get(str(profile.uuid))
        previous = DatingInvitation.objects.filter(token=accepted.invite).first() if accepted else None
        if joined or valid_invite(previous, profile):
            raise ValidationError({'detail': 'This invitation cannot be applied to this evening.'})
        accepted, _ = DatingInvitationAcceptance.objects.update_or_create(
            recipient=profile, date=invite_date, defaults={'inviter': invitation.inviter, 'invite': token},
        )
    event_id = visible_events(profile.user).filter(
        datingevening__enabled=True, datingevening__starts_at__date=invite_date,
        datingevening__ends_at__gt=database_time(timezone.now()),
    ).order_by('datingevening__starts_at', 'pk').values_list('public_id', flat=True).first()
    inviter_settings = getattr(invitation.inviter, 'datingprofile', None)
    pseudonym = inviter_settings.settings.get('pseudonym') if inviter_settings else None
    DatingInvitationView.objects.get_or_create(invite=token, recipient=profile)
    return {
        'inviter': {'pseudonym': pseudonym or 'Участник'},
        'accepted': bool(accepted and accepted.invite == token), 'date': str(invite_date),
        'event_id': event_id,
    }


def mark_invite_joined(profile, invite_date, now):
    if invite_date is None:
        Profile.objects.select_for_update(no_key=True).get(pk=profile.pk)
    accepted = DatingInvitationAcceptance.objects.filter(
        recipient=profile, date=invite_date, joined_at__isnull=True,
    ).first()
    if accepted:
        invitation = DatingInvitation.objects.select_for_update().filter(token=accepted.invite).first()
        if valid_invite(invitation, profile):
            accepted.joined_at = database_time(now)
            accepted.save(update_fields=['joined_at'])
            return accepted.inviter.user
