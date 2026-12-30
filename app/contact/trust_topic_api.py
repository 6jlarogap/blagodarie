import re
from uuid import UUID

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from django.utils.crypto import constant_time_compare
from rest_framework.exceptions import ParseError, PermissionDenied
from rest_framework.response import Response
from rest_framework.views import APIView

from users.models import Profile
from . import trust_topic
from .models import ApiAddOperationMixin, CurrentState, OperationType
from .trust_topic_models import TrustTopic, TrustTopicCallback


def integer(data, key, minimum=1, maximum=2**63 - 1):
    try:
        value = int(data[key])
    except (KeyError, ValueError, TypeError):
        raise ParseError(key)
    if not minimum <= value <= maximum:
        raise ParseError(key)
    return value


def profile_uuid(data, key):
    try:
        return UUID(str(data[key]))
    except (KeyError, ValueError):
        raise ParseError(key)


class TrustTopicAPI(ApiAddOperationMixin, APIView):
    def post(self, request):
        data = request.data
        token = data.get('tg_token')
        if not isinstance(token, str) or not token or not constant_time_compare(token, settings.TELEGRAM_BOT_TOKEN):
            raise PermissionDenied()
        action = data.get('action')
        if action == 'toggle':
            return Response(self.toggle(data))
        chat_id = integer(data, 'chat_id', -(2**63), -1)
        if action == 'get':
            return Response(trust_topic.topic_data(TrustTopic.objects.filter(chat_id=chat_id).first()))
        if action == 'configure':
            return Response(trust_topic.configure(
                chat_id, integer(data, 'owner_tg_id'), integer(data, 'thread_id', 2, 2**31 - 1),
            ))
        if action == 'disable':
            return Response(trust_topic.disable(chat_id))
        if action == 'availability':
            field = data.get('field')
            if field not in ('suspended', 'access_lost'):
                raise ParseError('field')
            return Response(trust_topic.availability(
                chat_id, integer(data, 'revision'), field, bool(integer(data, 'suspended', 0, 1)),
            ))
        if action == 'reserve':
            event = data.get('source_event')
            if not isinstance(event, str) or not re.fullmatch(r'[am][0-9]{1,31}', event):
                raise ParseError('source_event')
            profile = Profile.objects.filter(uuid=profile_uuid(data, 'profile_uuid')).first()
            if profile is None:
                return Response({})
            return Response(trust_topic.reserve(
                chat_id, integer(data, 'revision'), integer(data, 'source_thread_id'), event, profile,
            ))
        if action == 'finish':
            return Response(trust_topic.finish(
                chat_id, integer(data, 'delivery_id'), bool(integer(data, 'sent', 0, 1)),
            ))
        raise ParseError('action')

    @transaction.atomic
    def toggle(self, data):
        query_id = data.get('query_id')
        if not isinstance(query_id, str) or not query_id or len(query_id) > 64:
            raise ParseError('query_id')
        receipt, created = TrustTopicCallback.objects.get_or_create(query_id=query_id)
        if not created:
            return {**receipt.result, 'duplicate': True}
        actor_id = profile_uuid(data, 'actor_uuid')
        target_id = profile_uuid(data, 'profile_uuid')
        actor = Profile.objects.filter(uuid=actor_id).first()
        target = Profile.objects.select_for_update().filter(uuid=target_id).first()
        if actor is None or target is None:
            result = {'message': 'Профиль недоступен.'}
        elif actor.user_id == target.user_id:
            result = {'message': 'Доверие к своему профилю установить нельзя.'}
        else:
            trusts = CurrentState.objects.select_for_update().filter(
                user_from_id=actor.user_id, user_to_id=target.user_id,
                is_reverse=False, attitude=CurrentState.TRUST,
            ).exists()
            operation = OperationType.NULLIFY_ATTITUDE if trusts else OperationType.TRUST
            self.add_operation(actor.user, target, operation, None, int(timezone.now().timestamp()))
            target.refresh_from_db(fields=['trust_count'])
            name = target.user.get_full_name()
            result = {'message': f'Доверие снято. {name}' if trusts else f'Вы доверяете. {name}', 'count': target.trust_count}
        receipt.result = result
        receipt.save(update_fields=['result'])
        return result
