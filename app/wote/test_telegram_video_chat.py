import json
import uuid
from datetime import timedelta
from unittest.mock import patch

from django.test import TestCase, override_settings
from django.utils import timezone

from .live_models import LiveVoteEvent


@override_settings(TELEGRAM_BOT_TOKEN="test-token")
class TelegramVideoChatTests(TestCase):
    endpoint = "/api/video-vote/telegram-chat/"
    message_date = 1_800_000_000

    def service(self, kind, message_id=1, **fields):
        body = {
            "tg_token": "test-token",
            "chat_id": -100123,
            "kind": kind,
            "message_id": message_id,
            "message_date": self.message_date + message_id,
            "attempt_id": str(uuid.uuid4()),
            **fields,
        }
        response = self.client.post(self.endpoint, json.dumps(body), content_type="application/json")
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def test_schedule_start_end_replay_and_new_session(self):
        schedule = self.service("scheduled", scheduled_at=self.message_date + 60)
        self.assertEqual(schedule["status"], "pending")
        self.assertTrue(schedule["should_post"])
        duplicate = self.service("scheduled", scheduled_at=self.message_date + 60)
        self.assertEqual(duplicate["event_id"], schedule["event_id"])
        self.assertFalse(duplicate["should_post"])
        self.assertTrue(duplicate["posting_in_progress"])
        self.service("sending", event_id=schedule["event_id"], claim_token=schedule["claim_token"])
        self.service("posted", event_id=schedule["event_id"], claim_token=schedule["claim_token"], post_message_id=42)
        started = self.service("started", 2)
        self.assertEqual((started["event_id"], started["status"], started["post_message_id"]),
                         (schedule["event_id"], "live", 42))
        event = LiveVoteEvent.objects.get(public_id=started["event_id"])
        self.assertEqual(event.starts_at.timestamp(), self.message_date + 2)
        with patch("wote.live_views.telegram_user_id", return_value=123):
            event_url = f"/api/video-vote/events/{started['event_id']}"
            self.assertFalse(self.client.get(f"{event_url}/snapshot/").json()["is_host"])
            self.assertEqual(self.client.post(f"{event_url}/close/").status_code, 403)
        ended = self.service("ended", 3)
        self.assertEqual((ended["event_id"], ended["status"], ended["post_message_id"]),
                         (schedule["event_id"], "closed", 42))
        self.assertEqual(self.service("ended", 3), ended)
        next_session = self.service("started", 4)
        self.assertNotEqual(next_session["event_id"], schedule["event_id"])
        self.assertTrue(next_session["should_post"])
        replay = self.service("started", 2)
        self.assertEqual((replay["event_id"], replay["status"]), (schedule["event_id"], "closed"))
        self.assertTrue(replay["stale"])
        self.assertFalse(replay["should_post"])
        self.assertIsNone(replay["post_message_id"])

    def test_failed_publication_retries_and_groups_are_independent(self):
        first = self.service("started")
        second = self.service("started", chat_id=-100456)
        self.assertNotEqual(first["event_id"], second["event_id"])
        self.service("sending", event_id=first["event_id"], claim_token=first["claim_token"])
        self.service("failed", event_id=first["event_id"], claim_token=first["claim_token"])
        retried = self.service("started")
        self.assertEqual(retried["event_id"], first["event_id"])
        self.assertTrue(retried["should_post"])
        self.assertNotEqual(retried["claim_token"], first["claim_token"])

    def test_claim_replay_and_unknown_telegram_send_outcome(self):
        attempt_id = str(uuid.uuid4())
        first = self.service("started", attempt_id=attempt_id)
        retried = self.service("started", attempt_id=attempt_id)
        self.assertEqual(retried, first)
        claim = {"event_id": first["event_id"], "claim_token": first["claim_token"]}
        self.assertTrue(self.service("sending", **claim)["should_post"])
        self.assertTrue(self.service("sending", **claim)["should_post"])
        self.assertFalse(self.service("started", attempt_id=attempt_id)["should_post"])
        with patch("wote.telegram_video_chat.timezone.now", return_value=timezone.now() + timedelta(minutes=5)):
            ended = self.service("ended", 2)
            self.assertTrue(ended["posting_in_progress"])
            self.assertFalse(ended["should_post"])
            self.assertNotEqual(self.service("started", 3)["event_id"], first["event_id"])
            acknowledged = self.service("posted", post_message_id=42, **claim)
            self.assertEqual((acknowledged["status"], acknowledged["post_message_id"]), ("closed", 42))
            self.assertEqual(self.service("posted", post_message_id=42, **claim), acknowledged)

    def test_bad_timestamps_and_service_credentials_are_rejected(self):
        body = {
            "tg_token": "test-token", "chat_id": -100123, "kind": "started",
            "message_id": 1, "attempt_id": str(uuid.uuid4()),
        }
        for value in (None, True, 2**63 - 1, "1234"):
            with self.subTest(value=value):
                response = self.client.post(self.endpoint, {**body, "message_date": value},
                                            content_type="application/json")
                self.assertEqual(response.status_code, 400)
        response = self.client.post(self.endpoint, {**body, "tg_token": "wrong"},
                                    content_type="application/json")
        self.assertEqual(response.status_code, 401)
        self.assertFalse(LiveVoteEvent.objects.exists())
