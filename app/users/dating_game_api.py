from collections.abc import Mapping
from copy import deepcopy
from datetime import timezone as datetime_timezone
from functools import lru_cache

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
from .models import DatingGame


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
    if user:
        users[str(user.pk)] = user

    @lru_cache(maxsize=None)
    def reciprocal(first, second):
        return first in users and second in users and people_allow_each_other(users[first], users[second])

    def allowed(first, second):
        blocks = state.get('blocks', {})
        return second not in blocks.get(first, ()) and first not in blocks.get(second, ()) and reciprocal(*sorted((first, second)))

    return allowed


def profile_card(settings, previous, data):
    age = data.get('age', previous.get('age', settings['age']))
    gender = data.get('gender')
    adult = data.get('adult_confirmed', previous.get('adult_confirmed', settings['adult_confirmed']))
    pseudonym = data.get('pseudonym', previous.get('pseudonym', settings['pseudonym'])) or ''
    if type(age) is not int or not 18 <= age <= 120 or adult is not True:
        raise DatingActionError('Confirm you are an adult and enter your age.')
    if gender not in ('female', 'male'):
        raise DatingActionError('Choose a gender.')
    if not isinstance(pseudonym, str) or len(pseudonym) > 40:
        raise DatingActionError('Enter up to 40 characters for the display name.')
    return {'age': age, 'gender': gender, 'adult_confirmed': adult, 'pseudonym': pseudonym.strip()}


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
        settings = settings_for(profile)
        error = None
        with transaction.atomic():
            game, _ = DatingGame.objects.select_for_update().get_or_create(pk=1)
            now = aware_time(timezone.now()).astimezone(datetime_timezone.utc)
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
                        card = profile_card(settings, state['people'].get(actor, {}), data)
                    dating_game.act(state, actor, data, now, allowed, card)
                    if card is not None:
                        mark_invite_joined(profile, None, now)
                    if action == 'answer' and data.get('yes') is True:
                        pair = dating_game.current_pair(state['people'], state['pairs'], actor)
                        notify = notify or pair['stage'] == 'place'
                    elif action not in ('open', 'like', 'unlike'):
                        notify = True
                except DatingActionError as failure:
                    error = failure
            save_game(game, previous, notify)
            result = dating_game.view(state, actor, now, allowed)
            for key, value in result['profile'].items():
                if key != 'gender' and value is None:
                    result['profile'][key] = settings[key]
        if error:
            raise ValidationError({'detail': str(error)}) from error
        return Response(result)
