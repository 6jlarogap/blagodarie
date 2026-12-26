import hashlib
import hmac
import json
import time
from datetime import timedelta
from unittest.mock import patch
from urllib.parse import urlencode

from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from django.utils import timezone

from users.models import Oauth

from .live_models import LiveVote
from .live_views import live_counts


TOKEN = "video-vote-test-token"
API = "/api/video-vote/events/"


def init_data(user_id, token=TOKEN):
    fields = {
        "auth_date": str(int(time.time())),
        "user": json.dumps({"id": user_id, "first_name": "Test"}),
    }
    data = "\n".join(f"{key}={value}" for key, value in sorted(fields.items()))
    secret = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
    fields["hash"] = hmac.new(secret, data.encode(), hashlib.sha256).hexdigest()
    return urlencode(fields)


@override_settings(ROOT_URLCONF="wote.urls", TELEGRAM_BOT_TOKEN=TOKEN)
class LiveVoteTests(TestCase):
    def setUp(self):
        self.host_user = get_user_model().objects.create_user(username="11")
        self.viewer_user = get_user_model().objects.create_user(username="12")
        for user in (self.host_user, self.viewer_user):
            Oauth.objects.create(user=user, provider=Oauth.PROVIDER_TELEGRAM, uid=user.username)
        self.client = Client(enforce_csrf_checks=True)
        self.host = {"HTTP_X_TELEGRAM_INIT_DATA": init_data(11)}
        self.viewer = {"HTTP_X_TELEGRAM_INIT_DATA": init_data(12)}
        self.start = timezone.now()
        self.assertEqual(self.post(API, {"host_telegram_id": 11}).status_code, 401)
        result = self.post(API, {"host_telegram_id": 11, "tg_token": TOKEN})
        self.assertEqual(result.status_code, 201)
        self.event = API + result.json()["public_id"] + "/"

    def post(self, url, body, **headers):
        return self.client.post(url, body, content_type="application/json", **headers)

    def test_vote_replacement_cancellation_and_private_recovery(self):
        self.assertEqual(self.post(self.event + "start/", {}, **self.viewer).status_code, 403)
        self.assertEqual(self.post(self.event + "votes/", {"choice": "yes"}, **self.viewer).status_code, 409)
        with patch("wote.live_views.timezone.now", return_value=self.start):
            self.assertEqual(self.post(self.event + "start/", {}, **self.host).status_code, 200)
        with patch("wote.live_views.timezone.now", return_value=self.start + timedelta(seconds=2.2)):
            self.assertEqual(self.post(self.event + "votes/", {"choice": 1}, **self.viewer).status_code, 400)
            self.post(self.event + "votes/", {"choice": "yes", "second": 123}, **self.viewer)
            self.post(self.event + "votes/", {"choice": "unclear"}, **self.viewer)
            host = self.post(self.event + "votes/", {"choice": "yes"}, **self.host).json()
            unchanged = self.post(self.event + "votes/", {"choice": "yes"}, **self.host).json()
        self.assertEqual(unchanged["revision"], host["revision"])
        self.assertEqual(host["marks"], [{"second": 2, "choice": "yes"}])
        self.assertEqual(host["counts"], [{"second": 2, "yes": 1, "no": 0, "unclear": 1}])
        with patch("wote.live_views.timezone.now", return_value=self.start + timedelta(seconds=7)):
            viewer = self.client.delete(self.event + "votes/2/", **self.viewer).json()
        self.assertEqual(viewer["marks"], [])
        self.assertEqual(viewer["counts"], [{"second": 2, "yes": 1, "no": 0, "unclear": 0}])
        self.assertGreater(viewer["revision"], host["revision"])
        self.assertEqual(LiveVote.objects.count(), 1)
        self.assertEqual(self.client.get(self.event + "snapshot/", **self.host).json()["marks"], host["marks"])
        remaining = LiveVote.objects.get()
        LiveVote.objects.create(event=remaining.event, telegram_id=13, second=2, choice="no")
        LiveVote.objects.create(event=remaining.event, telegram_id=12, second=3, choice="unclear")
        viewer_only = [{"second": 3, "yes": 0, "no": 0, "unclear": 1}]
        current = self.client.get(self.event + "snapshot/", **self.viewer).json()
        self.assertEqual(current["counts"], viewer["counts"] + viewer_only)
        self.host_user.is_active = False
        self.host_user.save(update_fields=["is_active"])
        disabled = self.client.get(self.event + "snapshot/", **self.viewer).json()
        self.assertEqual(disabled["revision"], current["revision"])
        self.assertEqual(disabled["counts"], viewer_only)
        self.assertEqual(live_counts(remaining.event, 2), [{"second": 2, "yes": 0, "no": 0, "unclear": 0}])
        self.host_user.is_active = True
        self.host_user.save(update_fields=["is_active"])
        restored = self.client.get(self.event + "snapshot/", **self.viewer).json()
        self.assertEqual(restored["revision"], current["revision"])
        self.assertEqual(restored["counts"], current["counts"])
        self.assertEqual(LiveVote.objects.count(), 3)

    def test_transcript_requires_closed_event_and_host(self):
        self.assertEqual(
            self.client.get(self.event + "snapshot/", HTTP_X_TELEGRAM_INIT_DATA=init_data(11, "bad")).status_code,
            401,
        )
        self.post(self.event + "start/", {}, **self.host)
        transcript = {"recording_offset_seconds": -1.5, "segments": [{"start": 2, "end": 3, "text": "Test"}]}
        self.assertEqual(self.post(self.event + "transcript/", transcript, **self.host).status_code, 409)
        self.post(self.event + "close/", {}, **self.host)
        self.assertEqual(self.post(self.event + "votes/", {"choice": "yes"}, **self.host).status_code, 409)
        self.assertEqual(self.post(self.event + "transcript/", transcript, **self.viewer).status_code, 403)
        result = self.post(self.event + "transcript/", transcript, **self.host).json()
        self.assertEqual(result["recording_offset_seconds"], -1.5)
        self.assertEqual(result["transcript"], transcript["segments"])
        self.assertEqual(self.client.get(self.event + "snapshot/", **self.viewer).json()["transcript"], [])

    def test_youtube_event_metadata_validation(self):
        service = {"tg_token": TOKEN, "host_telegram_id": 11}
        for fields in (
            {"youtube_id": ""}, {"youtube_id": "abcdefghijé"}, {"youtube_id": "abcdefghijkx"},
            {"youtube_id": 123}, {"youtube_live": True},
            {"youtube_id": "abc_def-123", "youtube_live": "true"},
        ):
            with self.subTest(fields=fields):
                self.assertEqual(self.post(API, {**service, **fields}).status_code, 400)
        snapshot = self.client.get(self.event + "snapshot/", **self.viewer).json()
        self.assertEqual((snapshot["youtube_id"], snapshot["youtube_live"]), ("", False))

    def test_recording_votes_follow_seek_and_can_be_undone(self):
        from .live_events import change_payload

        created = self.post(API, {"tg_token": TOKEN, "host_telegram_id": 11, "youtube_id": "abc_def-123"})
        self.assertEqual(created.status_code, 201)
        self.assertEqual(set(created.json()), {"public_id", "recording_consent_required"})
        event = API + created.json()["public_id"] + "/"
        with patch("wote.live_events.close_old_connections"):
            self.assertIsNone(change_payload.func(created.json()["public_id"], None))
            live_payload = change_payload.func(self.event.rstrip("/").rsplit("/", 1)[1], None)
            self.assertEqual(live_payload["type"], "video_vote_changed")
        with patch("wote.live_views.timezone.now", return_value=self.start):
            pending = self.client.get(event + "snapshot/", **self.viewer)
            self.assertEqual(pending.json(), {"recording_consent_required": True})
            self.assertEqual(self.post(event + "votes/", {"choice": "yes"}).status_code, 401)
            body = {"choice": "yes", "position_seconds": 0}
            self.assertEqual(self.post(event + "votes/", body, **self.viewer).status_code, 403)
            self.assertEqual(self.post(event + "recording-consent/", {"consent": 1}, **self.viewer).status_code, 400)
            for headers in (self.viewer, self.host):
                allowed = self.post(event + "recording-consent/", {"consent": True}, **headers)
                self.assertEqual(allowed.status_code, 200)
                self.assertEqual(allowed.json()["status"], "pending")
                self.assertTrue(allowed.json()["recording_display_consent"])
            for action in ("start/", "close/"):
                rejected = self.post(event + action, {}, **self.host)
                self.assertEqual(rejected.status_code, 409)
                self.assertEqual(rejected.json()["error"], "recording_has_no_start_or_stop")
            transcript = {"recording_offset_seconds": 0, "segments": [{"start": 0, "end": 1, "text": "Test"}]}
            second = self.post(API, {"tg_token": TOKEN, "host_telegram_id": 11, "youtube_id": "abc_def-124"})
            other_event = API + second.json()["public_id"] + "/"
            self.assertTrue(self.client.get(other_event + "snapshot/", **self.viewer).json()["recording_display_consent"])
            self.assertEqual(self.post(event + "transcript/", transcript, **self.viewer).status_code, 403)
            self.assertEqual(self.post(event + "transcript/", transcript, **self.host).status_code, 200)
            for position in (None, True, -1, 0.5, "1", 2**31):
                with self.subTest(position=position):
                    body = {"choice": "yes", "position_seconds": position}
                    self.assertEqual(self.post(event + "votes/", body, **self.viewer).status_code, 400)
            self.assertEqual(self.post(event + "votes/", {"choice": "yes"}, **self.viewer).status_code, 400)
            for position, choice in ((2**31 - 1, "yes"), (0, "unclear"), (2**31 - 1, "no")):
                vote = self.post(event + "votes/", {"choice": choice, "position_seconds": position}, **self.viewer)
                self.assertEqual(vote.status_code, 200)
            self.assertEqual(vote.json()["marks"], [
                {"second": 0, "choice": "unclear"}, {"second": 2**31 - 1, "choice": "no"},
            ])
            host = self.client.get(event + "snapshot/", **self.host).json()
            self.assertEqual((host["youtube_id"], host["youtube_live"], host["marks"]), ("abc_def-123", False, []))
            undone = self.client.delete(event + f"votes/{2**31 - 1}/", **self.viewer)
        self.assertEqual(undone.status_code, 200)
        self.assertEqual(undone.json()["marks"], [{"second": 0, "choice": "unclear"}])
        remaining = LiveVote.objects.get()
        self.assertEqual(remaining.position_seconds, 0)
        self.assertTrue(remaining.recording_display_approved)
        self.assertEqual(undone.json()["counts"], [{"second": 0, "yes": 0, "no": 0, "unclear": 1}])
        self.viewer_user.is_active = False
        self.viewer_user.save(update_fields=["is_active"])
        disabled = self.client.get(event + "snapshot/", **self.host).json()
        self.assertEqual(disabled["revision"], undone.json()["revision"])
        self.assertEqual(disabled["counts"], [])
        self.viewer_user.is_active = True
        self.viewer_user.save(update_fields=["is_active"])
        restored = self.client.get(event + "snapshot/", **self.host).json()
        self.assertEqual(restored["revision"], disabled["revision"])
        self.assertEqual(restored["counts"], undone.json()["counts"])
        revoked = self.post(event + "recording-consent/", {"consent": False}, **self.viewer)
        self.assertEqual(revoked.json(), {"recording_consent_required": True})
        self.assertEqual(self.client.get(other_event + "snapshot/", **self.viewer).json(), revoked.json())
        self.assertEqual(self.client.delete(event + "votes/0/", **self.viewer).status_code, 403)
        self.assertTrue(LiveVote.objects.filter(pk=remaining.pk).exists())
        remaining.event.ends_at = self.start
        remaining.event.save(update_fields=["ends_at"])
        self.assertEqual(self.post(event + "votes/", body, **self.host).status_code, 409)

    def test_youtube_live_votes_use_receipt_time_and_keep_known_position_private(self):
        created = self.post(API, {
            "tg_token": TOKEN, "host_telegram_id": 11, "youtube_id": "abc_def-123", "youtube_live": True,
        })
        self.assertEqual(created.status_code, 201)
        event = API + created.json()["public_id"] + "/"
        with patch("wote.live_views.timezone.now", return_value=self.start):
            self.assertEqual(self.post(event + "start/", {}, **self.host).status_code, 200)
        with patch("wote.live_views.timezone.now", return_value=self.start + timedelta(seconds=42.2)):
            body = {"choice": "yes", "position_seconds": 17}
            known = self.post(event + "votes/", body, **self.viewer)
            self.assertEqual(known.status_code, 200)
            self.assertTrue(known.json()["youtube_live"])
            self.assertEqual(known.json()["marks"], [{"second": 42, "choice": "yes"}])
            self.assertEqual(self.post(event + "votes/", {"choice": "no"}, **self.host).status_code, 200)
        self.assertEqual(list(LiveVote.objects.order_by("telegram_id").values_list("second", "position_seconds")), [
            (42, None), (42, 17),
        ])
