import uuid
from datetime import datetime, timedelta, timezone as datetime_timezone

from django.conf import settings
from django.db import transaction
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from .live_models import LiveVoteEvent, TelegramVideoChat, TelegramVideoChatMessage
from .live_views import error, event_status, json_object, service_authenticated, update_event


POST_LEASE = timedelta(seconds=60)


def valid_message_id(value):
    return type(value) is int and 0 < value < 2**63


def telegram_time(value):
    if not valid_message_id(value):
        return None
    try:
        timestamp = datetime.fromtimestamp(value, tz=datetime_timezone.utc)
        return timestamp if settings.USE_TZ else timezone.make_naive(timestamp)
    except (OverflowError, OSError, ValueError):
        return None


def chat_response(event=None, claim_token=None, posting_in_progress=False, *, stale=False):
    return JsonResponse({
        "stale": stale,
        "event_id": event.public_id if event else None,
        "status": event_status(event) if event else None,
        "scheduled_at": event.scheduled_at if event else None,
        "starts_at": event.starts_at if event else None,
        "post_message_id": event.post_message_id if event and not stale else None,
        "should_post": claim_token is not None,
        "claim_token": claim_token,
        "posting_in_progress": posting_in_progress,
    })


def finish_post(chat_id, kind, body):
    try:
        event_id = uuid.UUID(str(body.get("event_id")))
        claim_token = uuid.UUID(str(body.get("claim_token")))
    except (TypeError, ValueError):
        return error("invalid_post_claim")
    post_message_id = body.get("post_message_id")
    if kind == "posted" and not valid_message_id(post_message_id):
        return error("invalid_post_message_id")
    event = LiveVoteEvent.objects.select_for_update().filter(
        public_id=event_id, telegram_chat_id=chat_id,
    ).first()
    if event is None:
        return error("event_not_found", 404)
    if kind == "posted" and event.post_message_id == post_message_id:
        return chat_response(event)
    if event.post_claim_token != claim_token:
        return error("post_claim_conflict", 409)
    if kind == "sending":
        if event.post_claim_until is not None:
            if event.post_claim_until <= timezone.now():
                return error("post_claim_expired", 409)
            # A send with an unknown outcome must not be retried after the lease expires.
            event.post_claim_until = None
            event.save(update_fields=["post_claim_until"])
        return chat_response(event, claim_token=claim_token)
    if kind == "posted" and event.post_claim_until is not None:
        return error("post_not_started", 409)
    event.post_message_id = post_message_id if kind == "posted" else None
    event.post_claim_token = None
    event.post_claim_until = None
    event.save(update_fields=["post_message_id", "post_claim_token", "post_claim_until"])
    return chat_response(event)


def apply_service_message(chat, event, kind, message_date, scheduled_at):
    if kind in ("scheduled", "started") and (event is None or event.ends_at is not None):
        event = LiveVoteEvent.objects.create(telegram_chat_id=chat.chat_id)
        chat.event = event
    if event is None:
        return None
    if kind == "scheduled" and event.starts_at is None and event.scheduled_at != scheduled_at:
        event.scheduled_at = scheduled_at
        update_event(event, ["scheduled_at"])
    elif kind == "started" and event.starts_at is None:
        event.starts_at = message_date
        update_event(event, ["starts_at"])
    elif kind == "ended" and event.ends_at is None:
        if event.starts_at is None or message_date >= event.starts_at:
            event.ends_at = message_date
            update_event(event, ["ends_at"])
    return event


@csrf_exempt
@never_cache
@require_POST
def telegram_video_chat(request):
    body = json_object(request)
    if not service_authenticated(body):
        return error("service_auth_required", 401)
    chat_id = body.get("chat_id")
    kind = body.get("kind")
    if type(chat_id) is not int or not -(2**63) <= chat_id < 0:
        return error("invalid_chat_id")
    if kind in ("sending", "posted", "failed"):
        with transaction.atomic():
            return finish_post(chat_id, kind, body)
    if kind not in ("scheduled", "started", "ended"):
        return error("invalid_service_kind")
    try:
        attempt_id = uuid.UUID(str(body.get("attempt_id")))
    except (TypeError, ValueError):
        return error("invalid_post_attempt")
    message_id = body.get("message_id")
    message_date = telegram_time(body.get("message_date"))
    scheduled_at = telegram_time(body.get("scheduled_at"))
    if not valid_message_id(message_id) or message_date is None:
        return error("invalid_service_message")
    if kind == "scheduled" and scheduled_at is None:
        return error("invalid_scheduled_at")

    with transaction.atomic():
        chat, _ = TelegramVideoChat.objects.select_for_update().get_or_create(chat_id=chat_id)
        if message_id < chat.message_id:
            message = TelegramVideoChatMessage.objects.select_related("event").filter(
                chat=chat, message_id=message_id,
            ).first()
            return chat_response(message.event if message else None, stale=True)
        event = None
        if chat.event_id is not None:
            event = LiveVoteEvent.objects.select_for_update().get(pk=chat.event_id)
        if message_id > chat.message_id:
            event = apply_service_message(chat, event, kind, message_date, scheduled_at)
            TelegramVideoChatMessage.objects.create(
                chat=chat, message_id=message_id, kind=kind, message_date=message_date, event=event,
            )
            chat.message_id = message_id
            chat.save(update_fields=["event", "message_id"])
        if event is None or event.post_message_id is not None:
            return chat_response(event)
        now = timezone.now()
        if event.post_claim_token is not None:
            if event.post_claim_until is None:
                return chat_response(event, posting_in_progress=True)
            if event.post_claim_until > now:
                if event.post_claim_token == attempt_id:
                    return chat_response(event, claim_token=attempt_id)
                return chat_response(event, posting_in_progress=True)
        event.post_claim_token = attempt_id
        event.post_claim_until = now + POST_LEASE
        event.save(update_fields=["post_claim_token", "post_claim_until"])
        return chat_response(event, claim_token=event.post_claim_token)
