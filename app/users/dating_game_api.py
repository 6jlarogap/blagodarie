from collections.abc import Mapping
from copy import deepcopy
from datetime import timezone as datetime_timezone
from functools import lru_cache
import logging
import re

from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from . import dating_game
from .dating import DatingAPI, actor_profile, settings_for
from .dating_access import people_allow_each_other
from .dating_clock import aware_time
from .dating_invites import mark_invite_joined
from .dating_live import notify_dating
from .dating_round import DatingActionError
from .models import DatingGame, Oauth, Profile, TelegramApiMixin


logger = logging.getLogger(__name__)


def notify_first_entry(inviter):
    try:
        sent = TelegramApiMixin().send_to_telegram(
            'По вашей ссылке новый участник впервые вошёл в лобби знакомств.', user=inviter,
        )
    except Exception:
        sent = False
    if not sent:
        logger.warning('First lobby entry notification could not be delivered')


def profile_point(profile):
    if profile is not None and profile.latitude is not None and profile.longitude is not None:
        return {'latitude': float(profile.latitude), 'longitude': float(profile.longitude)}
    return None


def access(state, user):
    ids = {key for key, person in state.get('people', {}).items() if person['active']}
    actor = str(user.pk) if user else None
    for pair in state.get('pairs', {}).values():
        if pair['stage'] != 'closed' and (actor is None or actor in pair['people']):
            ids.update(pair['people'])
    users = {
        str(item.pk): item for item in get_user_model().objects.filter(pk__in=ids, is_active=True).select_related('profile')
        if getattr(item, 'profile', None) and item.profile.owner_id is None
    }
    # Refresh the lobby before advancing a round, including in the background worker.
    people = state.get('people', {})
    for key, person in people.items():
        if not person['active']:
            continue
        point = profile_point(users[key].profile if key in users else None)
        person['point'] = point
        if point is None:
            dating_game.leave_lobby(people, key)
    if user:
        users[str(user.pk)] = user

    @lru_cache(maxsize=None)
    def reciprocal(first, second):
        return first in users and second in users and people_allow_each_other(users[first], users[second])

    def allowed(first, second):
        blocks = state.get('blocks', {})
        return second not in blocks.get(first, ()) and first not in blocks.get(second, ()) and reciprocal(*sorted((first, second)))

    return allowed


def completed_years(birthday, today):
    before_birthday = (today.month, today.day) < (birthday.month, birthday.day)
    return today.year - birthday.year - before_birthday


def demographics(profile, today):
    dob = profile.dob
    age = completed_years(dob.d, today) if dob and not (dob.no_month or dob.no_day) else None
    gender = {'f': 'female', 'm': 'male'}.get(profile.gender)
    return {'age': age, 'gender': gender}


def profile_card(profile, settings, previous, data, today):
    from app.models import UnclearDate

    card = demographics(profile, today)
    changes = {}
    if card['gender'] is None:
        gender = data.get('gender')
        if gender not in ('female', 'male'):
            raise DatingActionError('Choose a gender.')
        card['gender'] = gender
        changes['gender'] = 'f' if gender == 'female' else 'm'
    if card['age'] is None:
        value = data.get('dob')
        if not isinstance(value, str) or len(value) != 10 or UnclearDate.check_safe_str(value, format='ymd'):
            raise DatingActionError('Enter your full date of birth.')
        dob = UnclearDate.from_str_safe(value, format='ymd')
        if dob.no_month or dob.no_day or dob > today:
            raise DatingActionError('Enter a valid date of birth.')
        if profile.dob and not value.startswith(profile.dob.str_safe(format='ymd') + '-'):
            raise DatingActionError('Complete the date of birth in your profile.')
        card['age'] = completed_years(dob.d, today)
        changes['dob'] = dob
    if not 1 <= card['age'] <= 120:
        raise DatingActionError('Your age must be from 1 to 120.')
    pseudonym = data.get('pseudonym', previous.get('pseudonym', settings['pseudonym'])) or ''
    if not isinstance(pseudonym, str) or len(pseudonym) > 40:
        raise DatingActionError('Enter up to 40 characters for the display name.')
    card['pseudonym'] = pseudonym.strip()
    return card, changes


def save_game(game, previous, notify=True):
    if game.state == previous:
        return False
    game.save(update_fields=['state'])
    if notify:
        transaction.on_commit(notify_dating)
    return True


@transaction.atomic
def advance_game():
    game = DatingGame.objects.select_for_update().filter(pk=1).first()
    if not game:
        return False
    previous = deepcopy(game.state)
    now = aware_time(timezone.now()).astimezone(datetime_timezone.utc)
    dating_game.advance(game.state, now, access(game.state, None))
    return save_game(game, previous)


class DatingGameAPI(DatingAPI):
    def get(self, request):
        return self.run(request)

    def post(self, request):
        if not isinstance(request.data, Mapping):
            raise ValidationError({'detail': 'Expected an object.'})
        return self.run(request, request.data)

    def run(self, request, data=None):
        profile = actor_profile(request)
        actor = str(request.user.pk)
        error = None
        with transaction.atomic():
            game, _ = DatingGame.objects.select_for_update().get_or_create(pk=1)
            profile = Profile.objects.select_for_update().get(pk=profile.pk)
            settings = settings_for(profile)
            now = aware_time(timezone.now()).astimezone(datetime_timezone.utc)
            today = now.date()
            state = game.state
            previous = deepcopy(state)
            allowed = access(state, request.user)
            dating_game.advance(state, now, allowed, actor)
            notify = state != previous
            if data is not None:
                try:
                    card = None
                    action = data.get('action')
                    if action == 'join':
                        card, changes = profile_card(profile, settings, state['people'].get(actor, {}), data, today)
                    first_entry = card is not None and actor not in state['people']
                    dating_game.act(state, actor, data, now, allowed, card)
                    if card is not None:
                        if changes:
                            for field, value in changes.items():
                                setattr(profile, field, value)
                            update_fields = list(changes)
                            if 'dob' in changes:
                                update_fields.extend(('dob_no_month', 'dob_no_day'))
                            profile.save(update_fields=update_fields)
                        location = state['people'][actor]['point']
                        if profile.put_geodata(**location):
                            from .group_map_events import publish_map_changed
                            transaction.on_commit(lambda: publish_map_changed(request.user.pk), robust=True)
                        inviter = mark_invite_joined(profile, None, now) if first_entry else None
                        if inviter:
                            transaction.on_commit(lambda: notify_first_entry(inviter), robust=True)
                    if action == 'answer' and data.get('yes') is True:
                        pair = dating_game.current_pair(state['people'], state['pairs'], actor)
                        notify = notify or pair['stage'] == 'place'
                    elif action not in ('open', 'like', 'unlike'):
                        notify = True
                except DatingActionError as failure:
                    error = failure
            save_game(game, previous, notify)
            result = dating_game.view(state, actor, now, allowed)
            visible = {card['person_id']: card for card in result['participants']}
            for card in visible.values():
                card.update(age=None, gender=None, dob=None)
            visible_users = {key: person['lobby_id'] for key, person in state['people'].items()
                             if person['lobby_id'] in visible}
            profiles = Profile.objects.filter(user_id__in=visible_users).select_related('user')
            telegram_names = dict(Oauth.objects.filter(
                user_id__in=visible_users, provider=Oauth.PROVIDER_TELEGRAM,
            ).values_list('user_id', 'username'))
            for source in profiles:
                card = visible[visible_users[str(source.user_id)]]
                card.update(demographics(source, today))
                if card['age'] is not None:
                    card['dob'] = source.dob.str_safe(format='ymd')
                card['profile_uuid'] = str(source.uuid)
                username = telegram_names.get(source.user_id) or ''
                card['telegram_profile_url'] = f'https://t.me/{username}' if re.fullmatch(r'[A-Za-z0-9_]+', username) else None
                card['bot_profile_url'] = TelegramApiMixin().get_deeplink(source.user) or None
            result['game_point'] = profile_point(profile)
            if result['pair'] and result['pair']['stage'] == 'closed':
                pair = state['pairs'][result['pair']['id']]
                cancelled_by = pair.get('cancelled_by')
                if cancelled_by and cancelled_by != actor and actor in pair['people']:
                    source = Profile.objects.filter(user_id=cancelled_by, user__is_active=True).select_related('user').first()
                    if source and people_allow_each_other(request.user, source.user):
                        result['pair']['cancelled_by'] = str(source.uuid)
                        result['pair']['cancelled_profile_url'] = TelegramApiMixin().get_deeplink(source.user) or None
            result['profile'].update(demographics(profile, today))
            result['profile']['dob'] = profile.dob.str_safe(format='ymd') if profile.dob else None
            if result['profile']['pseudonym'] is None:
                result['profile']['pseudonym'] = settings['pseudonym']
        if error:
            raise ValidationError({'detail': str(error)}) from error
        return Response(result)
