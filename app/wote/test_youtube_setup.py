import json
from unittest.mock import patch
from uuid import uuid4

from django.test import TestCase, override_settings

from .live_models import LiveVoteEvent
from .live_views import youtube_broadcast_status


class YouTubeSetupTests(TestCase):
    def setUp(self):
        self.video_id = "YTCcR93y3d0"
        self.setup_url = f"/api/video-vote/setup/{uuid4()}/{self.video_id}/"

    def open(self, mode=None):
        return self.client.post(
            self.setup_url,
            {"mode": mode} if mode else {},
            content_type="application/json",
            HTTP_X_TELEGRAM_INIT_DATA="signed",
        )

    def test_setup_requires_telegram_before_lookup(self):
        with patch("wote.live_views.youtube_broadcast_status") as lookup:
            self.assertEqual(self.client.get(self.setup_url).status_code, 200)
            self.assertEqual(self.open().status_code, 401)
        lookup.assert_not_called()
        self.assertFalse(LiveVoteEvent.objects.exists())

    @patch("wote.live_views.telegram_user_id", return_value=123)
    @patch("wote.live_views.youtube_broadcast_status")
    def test_invalid_body_is_rejected_before_youtube_lookup(self, lookup, telegram_user_id):
        for body in ("not json", "[]"):
            response = self.client.post(
                self.setup_url,
                body,
                content_type="application/json",
                HTTP_X_TELEGRAM_INIT_DATA="signed",
            )
            self.assertEqual(response.status_code, 400)
        lookup.assert_not_called()
        self.assertFalse(LiveVoteEvent.objects.exists())

    @patch("wote.live_views.telegram_user_id", return_value=123)
    @patch("wote.live_views.youtube_broadcast_status")
    def test_upcoming_waits_and_live_creation_is_idempotent(self, lookup, telegram_user_id):
        lookup.return_value = "upcoming"
        self.assertEqual(self.open().json(), {"status": "upcoming"})
        self.assertEqual(self.open("recording").json(), {"status": "upcoming"})
        self.assertFalse(LiveVoteEvent.objects.exists())
        lookup.return_value = "live"
        event_id = self.open().json()["public_id"]
        event = LiveVoteEvent.objects.get(public_id=event_id)
        self.assertEqual(event.host_telegram_id, 123)
        self.assertEqual(event.youtube_id, self.video_id)
        self.assertTrue(event.youtube_live)
        lookup.reset_mock()
        self.assertEqual(self.open("recording").json()["public_id"], event_id)
        lookup.assert_not_called()
        self.assertTrue(LiveVoteEvent.objects.get(public_id=event_id).youtube_live)

    @patch("wote.live_views.telegram_user_id", return_value=123)
    @patch("wote.live_views.youtube_broadcast_status", return_value=None)
    def test_unavailable_waits_for_host_choice(self, lookup, telegram_user_id):
        self.assertEqual(self.open().json(), {"status": "unavailable"})
        self.assertFalse(LiveVoteEvent.objects.exists())
        self.assertEqual(self.open("invalid").status_code, 400)
        event_id = self.open("recording").json()["public_id"]
        self.assertFalse(LiveVoteEvent.objects.get(public_id=event_id).youtube_live)

    @patch("wote.live_views.telegram_user_id", return_value=123)
    @patch("wote.live_views.youtube_broadcast_status", return_value="none")
    def test_recording_is_detected(self, lookup, telegram_user_id):
        event_id = self.open().json()["public_id"]
        self.assertFalse(LiveVoteEvent.objects.get(public_id=event_id).youtube_live)

    @override_settings(TELEGRAM_BOT_USERNAME="DoveraBot")
    def test_setup_controls_share_the_configured_bot_link(self):
        event = LiveVoteEvent.objects.create(host_telegram_id=123, youtube_id=self.video_id)
        url = f"/api/video-vote/events/{event.public_id}/"
        self.assertNotContains(self.client.get(url), 'id="share"')
        self.assertContains(
            self.client.get(f"{url}?share=1&bot=UntrustedBot"),
            f"https://t.me/share/url?url=https%3A%2F%2Ft.me%2FDoveraBot%3Fstartapp%3Dv_{event.public_id.hex}",
        )

    @override_settings(YOUTUBE_DATA_API_KEY="test-key")
    @patch("wote.live_views.urlopen")
    def test_youtube_lookup_handles_response_and_failure(self, urlopen):
        response = urlopen.return_value.__enter__.return_value
        response.read.return_value = json.dumps({
            "items": [{"snippet": {"liveBroadcastContent": "live"}}],
        }).encode()
        self.assertEqual(youtube_broadcast_status(self.video_id), "live")
        self.assertTrue(urlopen.call_args.args[0].startswith("https://www.googleapis.com/youtube/v3/videos?"))
        response.read.return_value = b'{"items":[]}'
        self.assertIsNone(youtube_broadcast_status(self.video_id))
        urlopen.side_effect = TimeoutError
        self.assertIsNone(youtube_broadcast_status(self.video_id))
