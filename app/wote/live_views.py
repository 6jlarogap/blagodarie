import hmac
import json
import math
import re
import time
from urllib.parse import urlencode
from urllib.request import urlopen
from uuid import NAMESPACE_URL, uuid5
from functools import wraps

from django.conf import settings
from django.db import transaction
from django.db.models import CharField, Count, Exists, OuterRef
from django.db.models.functions import Cast
from django.http import JsonResponse
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from users.models import Oauth
from users.views import ApiAuthTelegram, ServiceException

from .live_events import publish_event_change
from .live_models import LiveVote, LiveVoteEvent, LiveVoteRecordingConsent


def telegram_user_id(init_data):
    try:
        identity = ApiAuthTelegram().check_web_app_input(init_data)
        telegram_id = int(identity["id"])
        auth_date = int(identity["auth_date"])
    except (ServiceException, TypeError, ValueError, RecursionError):
        return None
    if 0 < telegram_id < 2**63 and auth_date <= int(time.time()) + 60:
        return telegram_id


def error(message, status=400):
    return JsonResponse({"error": message}, status=status)


def json_object(request):
    try:
        body = json.loads(request.body)
    except (ValueError, RecursionError):
        return {}
    return body if isinstance(body, dict) else {}


def live_counts(event, second=None):
    telegram = Oauth.objects.filter(
        provider=Oauth.PROVIDER_TELEGRAM,
        user__is_active=True,
        uid=Cast(OuterRef("telegram_id"), CharField()),
    )
    votes = LiveVote.objects.filter(Exists(telegram), event=event)
    buckets = {}
    if second is not None:
        buckets[second] = dict.fromkeys(LiveVote.Choice.values, 0)
        votes = votes.filter(second=second)
    for row in votes.values("second", "choice").annotate(total=Count("pk")).order_by("second"):
        counts = buckets.setdefault(row["second"], dict.fromkeys(LiveVote.Choice.values, 0))
        counts[row["choice"]] = row["total"]
    return [{"second": second, **counts} for second, counts in buckets.items()]


def service_authenticated(body):
    token = body.get("tg_token")
    return (
        isinstance(token, str) and settings.TELEGRAM_BOT_TOKEN
        and hmac.compare_digest(token.encode(errors="surrogatepass"), settings.TELEGRAM_BOT_TOKEN.encode())
    )


def event_status(event):
    if event.ends_at is not None:
        return "closed"
    if event.starts_at is not None:
        return "live"
    return "pending"


def snapshot(event, telegram_id, now, *, include_public_id=False):
    recording = bool(event.youtube_id and not event.youtube_live)
    if recording and not LiveVoteRecordingConsent.objects.filter(telegram_id=telegram_id, consent=True).exists():
        data = {"recording_consent_required": True}
        if include_public_id:
            data["public_id"] = event.public_id
        return JsonResponse(data)
    is_host = event.host_telegram_id is not None and event.host_telegram_id == telegram_id
    return JsonResponse({
        "public_id": event.public_id,
        "scheduled_at": event.scheduled_at,
        "starts_at": event.starts_at,
        "ends_at": event.ends_at,
        "youtube_id": event.youtube_id,
        "youtube_live": event.youtube_live,
        "server_now": now,
        "status": event_status(event),
        "counts": live_counts(event),
        "marks": list(
            LiveVote.objects.filter(event=event, telegram_id=telegram_id)
            .order_by("second").values("second", "choice")
        ),
        "transcript": event.transcript if is_host else [],
        "recording_offset_seconds": event.recording_offset_seconds if is_host else None,
        "revision": event.revision,
        "is_host": is_host,
        "recording_display_consent": recording,
    })


def event_endpoint(view):
    @csrf_exempt
    @never_cache
    @wraps(view)
    def authenticated(request, public_id, **kwargs):
        telegram_id = telegram_user_id(request.headers.get("X-Telegram-Init-Data", ""))
        if telegram_id is None:
            return error("telegram_auth_required", 401)
        now = timezone.now()
        with transaction.atomic():
            event = LiveVoteEvent.objects.select_for_update().filter(public_id=public_id).first()
            if event is None:
                return error("event_not_found", 404)
            if (
                event.youtube_id and not event.youtube_live and
                view.__name__ not in {"event_snapshot", "recording_consent"} and
                not LiveVoteRecordingConsent.objects.select_for_update().filter(
                    telegram_id=telegram_id, consent=True,
                ).exists()
            ):
                return error("recording_display_consent_required", 403)
            return view(request, event, telegram_id, now, **kwargs)

    return authenticated


def update_event(event, fields, second=None):
    event.revision += 1
    event.changed_second = second
    event.save(update_fields=[*fields, "revision", "changed_second"])
    transaction.on_commit(lambda: publish_event_change(event.public_id), robust=True)


@csrf_exempt
@never_cache
@require_POST
def create_event(request):
    body = json_object(request)
    if not service_authenticated(body):
        return error("service_auth_required", 401)
    telegram_id = body.get("host_telegram_id")
    if type(telegram_id) is not int or not 0 < telegram_id < 2**63:
        return error("invalid_host")
    youtube_id = body.get("youtube_id", "")
    youtube_live = body.get("youtube_live", False)
    if "youtube_id" in body and (
        not isinstance(youtube_id, str) or re.fullmatch(r"[A-Za-z0-9_-]{11}", youtube_id) is None
    ):
        return error("invalid_youtube_id")
    if type(youtube_live) is not bool or (youtube_live and not youtube_id):
        return error("invalid_youtube_live")
    event = LiveVoteEvent.objects.create(
        host_telegram_id=telegram_id, youtube_id=youtube_id, youtube_live=youtube_live,
    )
    response = snapshot(event, telegram_id, timezone.now(), include_public_id=True)
    response.status_code = 201
    return response


@require_GET
def live_app(request, public_id):
    context = {"public_id": public_id}
    username = getattr(settings, "TELEGRAM_BOT_USERNAME", None)
    if request.GET.get("share") == "1" and username:
        audience_url = f"https://t.me/{username}?startapp=v_{public_id.hex}"
        context["share_url"] = "https://t.me/share/url?" + urlencode({"url": audience_url})
    return render(request, "video_vote/index.html", context)


def youtube_broadcast_status(youtube_id):
    api_key = getattr(settings, "YOUTUBE_DATA_API_KEY", "")
    if not api_key:
        return None
    query = urlencode({
        "part": "snippet",
        "id": youtube_id,
        "fields": "items(snippet/liveBroadcastContent)",
        "key": api_key,
    })
    try:
        with urlopen(f"https://www.googleapis.com/youtube/v3/videos?{query}", timeout=3) as response:
            data = json.loads(response.read(65536))
        status = data["items"][0]["snippet"]["liveBroadcastContent"]
    except (OSError, ValueError, KeyError, IndexError, TypeError):
        return None
    return status if status in ("live", "upcoming", "none") else None


@csrf_exempt
@never_cache
@require_http_methods(["GET", "POST"])
def setup_youtube_event(request, launch_id, youtube_id):
    if re.fullmatch(r"[A-Za-z0-9_-]{11}", youtube_id) is None:
        return error("invalid_youtube_id")
    if request.method == "GET":
        return render(request, "video_vote/setup.html")
    telegram_id = telegram_user_id(request.headers.get("X-Telegram-Init-Data", ""))
    if telegram_id is None:
        return error("telegram_auth_required", 401)
    try:
        body = json.loads(request.body)
    except (UnicodeDecodeError, json.JSONDecodeError):
        return error("invalid_body")
    if not isinstance(body, dict):
        return error("invalid_body")
    mode = body.get("mode")
    if mode is not None and mode not in ("live", "recording"):
        return error("invalid_mode")

    public_id = uuid5(NAMESPACE_URL, f"video-vote:{telegram_id}:{launch_id}:{youtube_id}")
    if not LiveVoteEvent.objects.filter(public_id=public_id).exists():
        status = youtube_broadcast_status(youtube_id)
        if status == "upcoming":
            return JsonResponse({"status": "upcoming"})
        if status is None and mode is None:
            return JsonResponse({"status": "unavailable"})
        LiveVoteEvent.objects.get_or_create(
            public_id=public_id,
            defaults={
                "host_telegram_id": telegram_id,
                "youtube_id": youtube_id,
                "youtube_live": status == "live" or (status is None and mode == "live"),
            },
        )
    return JsonResponse({"public_id": public_id})


@event_endpoint
@require_GET
def event_snapshot(request, event, telegram_id, now):
    return snapshot(event, telegram_id, now)


@event_endpoint
@require_POST
def start_event(request, event, telegram_id, now):
    if telegram_id != event.host_telegram_id:
        return error("host_required", 403)
    if event.youtube_id and not event.youtube_live:
        return error("recording_has_no_start_or_stop", 409)
    if event.ends_at is not None:
        return error("event_closed", 409)
    if event.starts_at is None:
        event.starts_at = now
        update_event(event, ["starts_at"])
    return snapshot(event, telegram_id, now)


@event_endpoint
@require_POST
def close_event(request, event, telegram_id, now):
    if telegram_id != event.host_telegram_id:
        return error("host_required", 403)
    if event.youtube_id and not event.youtube_live:
        return error("recording_has_no_start_or_stop", 409)
    if event.starts_at is None or now < event.starts_at:
        return error("event_not_started", 409)
    if event.ends_at is None:
        event.ends_at = now
        update_event(event, ["ends_at"])
    return snapshot(event, telegram_id, now)


@event_endpoint
@require_POST
def recording_consent(request, event, telegram_id, now):
    if not event.youtube_id or event.youtube_live:
        return error("recording_required", 409)
    consent = json_object(request).get("consent")
    if type(consent) is not bool:
        return error("invalid_consent")
    LiveVoteRecordingConsent.objects.update_or_create(telegram_id=telegram_id, defaults={"consent": consent})
    return snapshot(event, telegram_id, now)


@event_endpoint
@require_POST
def cast_vote(request, event, telegram_id, now):
    recording = bool(event.youtube_id and not event.youtube_live)
    if event.ends_at is not None or (
        not recording and (event.starts_at is None or now < event.starts_at)
    ):
        return error("event_not_live", 409)
    body = json_object(request)
    choice = body.get("choice")
    if choice not in LiveVote.Choice.values:
        return error("invalid_choice")
    position = body.get("position_seconds")
    if "position_seconds" in body and (type(position) is not int or not 0 <= position <= 2**31 - 1):
        return error("invalid_position_seconds")
    if recording:
        if position is None:
            return error("position_seconds_required")
        second = position
    else:
        second = int((now - event.starts_at).total_seconds())
    if not event.youtube_id:
        position = None
    vote, created = LiveVote.objects.get_or_create(
        event=event, second=second, telegram_id=telegram_id,
        defaults={"choice": choice, "position_seconds": position, "recording_display_approved": recording},
    )
    if not created and (
        vote.choice != choice or vote.position_seconds != position or (recording and not vote.recording_display_approved)
    ):
        vote.choice = choice
        vote.position_seconds = position
        vote.recording_display_approved = recording
        vote.save(update_fields=["choice", "position_seconds", "recording_display_approved"])
        created = True
    if created:
        update_event(event, [], second)
    return snapshot(event, telegram_id, now)


@event_endpoint
@require_http_methods(["DELETE"])
def cancel_vote(request, event, telegram_id, now, second):
    recording = bool(event.youtube_id and not event.youtube_live)
    if event.ends_at is not None or (not recording and event.starts_at is None):
        return error("event_not_live", 409)
    if second > 2**31 - 1 or (
        not recording and second > (now - event.starts_at).total_seconds()
    ):
        return error("invalid_second")
    deleted, _ = LiveVote.objects.filter(event=event, second=second, telegram_id=telegram_id).delete()
    if deleted:
        update_event(event, [], second)
    return snapshot(event, telegram_id, now)


def finite_number(value):
    return type(value) in (int, float) and abs(value) <= 10**9 and math.isfinite(value)


@event_endpoint
@require_POST
def import_transcript(request, event, telegram_id, now):
    if telegram_id != event.host_telegram_id:
        return error("host_required", 403)
    if event.ends_at is None and (not event.youtube_id or event.youtube_live):
        return error("event_not_closed", 409)
    body = json_object(request)
    offset = body.get("recording_offset_seconds")
    segments = body.get("segments")
    if not finite_number(offset) or not isinstance(segments, list) or not segments:
        return error("invalid_transcript")
    transcript = []
    previous_start = 0
    for segment in segments:
        if not isinstance(segment, dict):
            return error("invalid_segment")
        start, end, text = (segment.get(key) for key in ("start", "end", "text"))
        if (
            not finite_number(start) or not finite_number(end) or not previous_start <= start < end
            or not isinstance(text, str) or not text.strip()
            or "\0" in text or any(0xD800 <= ord(char) <= 0xDFFF for char in text)
        ):
            return error("invalid_segment")
        transcript.append({"start": start, "end": end, "text": text})
        previous_start = start
    event.recording_offset_seconds = offset
    event.transcript = transcript
    update_event(event, ["recording_offset_seconds", "transcript"])
    return snapshot(event, telegram_id, now)
