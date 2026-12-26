import json
from datetime import timedelta
from inspect import unwrap
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import RequestFactory, TestCase
from django.utils import timezone

from contact.models import CurrentState
from users.models import Oauth, Profile

from .live_models import LiveVote, LiveVoteEvent, LiveVoteRecordingConsent
from .live_participants import participants


class LiveParticipantsTests(TestCase):
    def setUp(self):
        self.viewer = 101
        self.event = self.create_event()
        self.factory = RequestFactory()
        LiveVoteRecordingConsent.objects.bulk_create(
            [LiveVoteRecordingConsent(telegram_id=member, consent=True) for member in (101, 102, 103)]
        )

    def create_event(self, **fields):
        now = timezone.now()
        return LiveVoteEvent.objects.create(
            starts_at=now, ends_at=now + timedelta(hours=1), youtube_id='k7gYv0rBx2Q', **fields,
        )

    def vote(self, telegram_id, position, *, event=None, approved=True):
        return LiveVote.objects.create(
            event=event or self.event,
            telegram_id=telegram_id,
            second=position,
            position_seconds=position,
            choice='yes',
            recording_display_approved=approved,
        )

    def profile(self, telegram_id, name, latitude, longitude):
        user = get_user_model().objects.create_user(username=str(telegram_id), first_name=name)
        Oauth.objects.create(user=user, provider=Oauth.PROVIDER_TELEGRAM, uid=str(telegram_id))
        profile, _ = Profile.objects.update_or_create(
            user=user, defaults={'latitude': latitude, 'longitude': longitude},
        )
        return profile

    def view(self, query='', event=None, viewer=None):
        return unwrap(participants)(
            self.factory.get('/participants/' + query),
            event or self.event,
            viewer or self.viewer,
            timezone.now(),
        )

    def selected(self, query=''):
        with patch('wote.live_participants.participant_views') as render:
            render.side_effect = lambda request, votes, viewer: {
                'selected': sorted(set(votes.values_list('telegram_id', flat=True))),
            }
            response = self.view(query)
        self.assertEqual(response.status_code, 200)
        return json.loads(response.content)['selected']

    def test_selects_current_event_inclusive_player_range(self):
        self.vote(102, 1)
        self.vote(102, 2)
        self.vote(103, 3)
        self.vote(101, 2, event=self.create_event())
        self.assertEqual(self.selected(), [102, 103])
        self.assertEqual(self.selected('?start=2&end=3'), [102, 103])
        self.assertEqual(self.selected('?start=2&end=2'), [102])
        self.assertEqual(self.selected('?start=4&end=4'), [])

    def test_last_vote_undo_and_consent_gate(self):
        last = self.vote(102, 1)
        self.vote(103, 1, approved=False)
        self.vote(104, 1)
        self.assertEqual(self.selected(), [102])
        last.delete()
        self.assertEqual(self.selected(), [])
        self.vote(102, 2)
        LiveVoteRecordingConsent.objects.filter(telegram_id=102).update(consent=False)
        self.assertEqual(self.selected(), [])
        self.assertEqual(self.view(viewer=102).status_code, 403)
        self.assertEqual(self.view(viewer=104).status_code, 403)

    def test_invalid_ranges_and_live_event(self):
        for query in (
            '?start=1', '?start=2&end=1', '?start=-1&end=1',
            '?start=1&end=2.5', '?start=1&start=2&end=3', '?start=0&end=2147483648',
        ):
            with self.subTest(query=query):
                self.assertEqual(self.view(query).status_code, 400)
        self.assertEqual(self.view(event=self.create_event(youtube_live=True)).status_code, 404)

    def test_coordinates_and_names_follow_profile_visibility(self):
        self.vote(102, 1)
        self.vote(103, 1)
        self.assertEqual(json.loads(self.view().content), {'map': [], 'sphere': []})

        viewer = self.profile(101, 'Viewer', 40, 50)
        member = self.profile(102, 'Member', 41, 51)
        without_point = self.profile(103, 'Without point', None, None)
        self.assertEqual(json.loads(self.view().content), {'map': [], 'sphere': []})

        for profile in (member, without_point):
            CurrentState.objects.create(
                user_from=viewer.user, user_to=profile.user, attitude=CurrentState.TRUST, is_reverse=False,
            )
        self.assertEqual(json.loads(self.view().content), {
            'map': [{'name': 'Member', 'latitude': 41.0, 'longitude': 51.0}],
            'sphere': [{'name': 'Member'}, {'name': 'Without point'}],
        })

        member.user.is_active = False
        member.user.save(update_fields=['is_active'])
        self.assertEqual(json.loads(self.view().content), {
            'map': [],
            'sphere': [{'name': 'Without point'}],
        })
        member.user.is_active = True
        member.user.save(update_fields=['is_active'])

        CurrentState.objects.filter(user_from=viewer.user, user_to=member.user).update(
            attitude=CurrentState.MISTRUST,
        )
        self.assertEqual(json.loads(self.view().content), {
            'map': [],
            'sphere': [{'name': 'Without point'}],
        })
