from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import TestCase
from django.utils import timezone

from users.models import Profile
from . import trust_topic
from .models import CurrentState, OperationType
from .trust_topic_api import TrustTopicAPI


class TrustTopicTests(TestCase):
    def setUp(self):
        self.chat_id = -10012345
        self.target = self.profile('target')
        self.actor = self.profile('actor')
        self.configure(40)

    def profile(self, name):
        user = User.objects.create_user(username=name, first_name=name)
        return Profile.objects.get_or_create(user=user)[0]

    def configure(self, thread_id):
        self.topic = trust_topic.configure(self.chat_id, 30, thread_id)

    def reserve(self, event, thread_id=1):
        return trust_topic.reserve(self.chat_id, self.topic['revision'], thread_id, event, self.target)

    def test_delivery_is_deduplicated_and_cooldown_does_not_move(self):
        now = timezone.now()
        with patch.object(trust_topic.timezone, 'now', return_value=now):
            self.assertEqual(self.reserve('m1', thread_id=40), {})
            first = self.reserve('a2')
            self.assertEqual(first['thread_id'], 40)
            self.assertEqual(self.reserve('a2'), {})
            trust_topic.finish(self.chat_id, first['delivery_id'], True)
        with patch.object(trust_topic.timezone, 'now', return_value=now + timedelta(minutes=59)):
            self.assertEqual(self.reserve('m3'), {})
        with patch.object(trust_topic.timezone, 'now', return_value=now + timedelta(hours=1)):
            self.configure(41)
            self.assertEqual(self.reserve('m3'), {})
            self.assertEqual(self.reserve('m4')['thread_id'], 41)

    def test_unconfirmed_delivery_holds_reservation_for_an_hour(self):
        now = timezone.now()
        with patch.object(trust_topic.timezone, 'now', return_value=now):
            self.assertTrue(self.reserve('m1'))
        with patch.object(trust_topic.timezone, 'now', return_value=now + timedelta(minutes=5)):
            self.assertEqual(self.reserve('m1'), {})
            self.assertEqual(self.reserve('m2'), {})
        with patch.object(trust_topic.timezone, 'now', return_value=now + timedelta(hours=1)):
            self.assertEqual(self.reserve('m1'), {})
            self.assertEqual(self.reserve('m2'), {})
            self.assertTrue(self.reserve('m3'))

    def test_confirmed_refusal_releases_preflight_slot(self):
        pending = self.reserve('m1')
        trust_topic.finish(self.chat_id, pending['delivery_id'], False)
        self.assertEqual(self.reserve('m1'), {})
        self.assertTrue(self.reserve('m2'))

    def test_one_notification_until_both_access_and_topic_have_recovered(self):
        revision = self.topic['revision']
        update = lambda field, lost: trust_topic.availability(self.chat_id, revision, field, lost)
        self.assertTrue(update('access_lost', True)['notify'])
        self.assertFalse(update('suspended', True)['notify'])
        self.assertEqual(update('suspended', True), {})
        update('access_lost', False)
        self.assertEqual(self.reserve('m10'), {})
        update('suspended', False)
        self.assertTrue(self.reserve('m11'))
        trust_topic.disable(self.chat_id)
        self.assertEqual(update('access_lost', False), {})
        self.assertEqual(self.reserve('m12'), {})

    def test_toggle_replaces_mistrust_replays_and_removes_trust(self):
        OperationType.objects.get_or_create(pk=OperationType.TRUST, defaults={'title': 'Trust'})
        OperationType.objects.get_or_create(pk=OperationType.NULLIFY_ATTITUDE, defaults={'title': 'Remove attitude'})
        CurrentState.objects.create(user_from=self.actor.user, user_to=self.target.user, attitude=CurrentState.MISTRUST)
        api = TrustTopicAPI()
        data = {'query_id': 'first', 'actor_uuid': self.actor.uuid, 'profile_uuid': self.target.uuid}
        first = api.toggle(data)
        self.assertEqual(first['count'], 1)
        self.assertEqual(api.toggle(data), {**first, 'duplicate': True})
        self.assertEqual(api.toggle({**data, 'query_id': 'second'})['count'], 0)
        self.assertFalse(CurrentState.objects.filter(
            user_from=self.actor.user, user_to=self.target.user, is_reverse=False,
            attitude__in=(CurrentState.TRUST, CurrentState.MISTRUST),
        ).exists())
        self.assertNotIn('count', api.toggle({**data, 'query_id': 'self', 'profile_uuid': self.actor.uuid}))
