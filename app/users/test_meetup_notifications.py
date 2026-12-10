from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from contact.models import CurrentState

from .models import MeetupAssignment, MeetupEvent, Oauth, Profile, TgGroup


class MeetupNotificationTests(TestCase):
    url = '/api/group/evening/meetups/'

    def setUp(self):
        self.group = TgGroup.objects.create(chat_id=-491, title='Pilot', type='group')
        self.actor = User.objects.create_user(username='participant')
        self.host = User.objects.create_user(username='host')
        for uid, user in enumerate((self.actor, self.host), start=1):
            Profile.objects.create(user=user, latitude=1, longitude=2)
            Oauth.objects.create(user=user, provider=Oauth.PROVIDER_TELEGRAM, uid=str(uid)).groups.add(self.group)
        self.event = MeetupEvent.objects.create(
            group=self.group, owner=self.host, address='Current', latitude=1, longitude=2, approved=True, enabled=True,
        )
        self.client = APIClient()
        self.client.force_authenticate(self.actor)

    def test_repeat_go_notifies_only_the_event_it_leaves(self):
        old_group = TgGroup.objects.create(chat_id=-492, title='Other pilot', type='group')
        old_host = User.objects.create_user(username='old-host')
        old_event = MeetupEvent.objects.create(
            group=old_group, owner=old_host, address='Former', latitude=1, longitude=2, approved=True, enabled=True,
        )
        assigned_at = timezone.now()
        assignment = MeetupAssignment.objects.create(
            group=self.group, user=self.actor, event=self.event, assigned_at=assigned_at,
        )
        MeetupAssignment.objects.create(
            group=old_group, user=self.actor, event=old_event, assigned_at=assigned_at - timedelta(minutes=1),
        )

        with patch('users.meetups.send_assignment'), patch('users.meetups.notify_owners') as notify_owners:
            with self.captureOnCommitCallbacks(execute=True):
                response = self.client.post(self.url, {
                    'action': 'go', 'chat_id': self.group.chat_id, 'participate': True,
                    'visible_event_ids': [self.event.pk],
                }, format='json')

        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data['assignment']['id'], self.event.pk)
        self.assertEqual(MeetupAssignment.objects.get(user=self.actor), assignment)
        assignment.refresh_from_db()
        self.assertEqual(assignment.assigned_at, assigned_at)
        notify_owners.assert_called_once_with({old_event.pk})

    def test_explicit_mistrust_in_either_direction_hides_event_and_blocks_actions(self):
        scope = {'chat_id': self.group.chat_id, 'filters': '1'}
        shared = {'action': 'shared', 'event_id': self.event.public_id}
        go = {'action': 'go', 'participate': True, 'visible_event_ids': [self.event.pk], **scope}
        self.assertEqual(self.client.get(self.url, shared).status_code, 200)
        state = self.client.get(self.url, scope).data
        self.assertEqual([event['id'] for event in state['events']], [self.event.pk])
        self.assertEqual(state['total_count'], 1)
        response = self.client.post(self.url, go, format='json')
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data['assignment']['id'], self.event.pk)

        for source, target in ((self.actor, self.host), (self.host, self.actor)):
            with self.subTest(source=source.username):
                distrust = CurrentState.objects.create(user_from=source, user_to=target, attitude=CurrentState.MISTRUST)
                state = self.client.get(self.url, scope).data
                self.assertEqual(state, {'events': [], 'assignment': None, 'total_count': 0})
                mine = self.client.get(self.url, {'action': 'mine', **scope}).data
                self.assertEqual(mine['total_count'], 0)
                self.assertEqual(self.client.get(self.url, shared).status_code, 404)
                for action in ('place', 'send_location', 'share_location'):
                    direct = {'action': action, 'shared': True, 'public_id': self.event.public_id}
                    scoped = {'action': action, 'event_id': self.event.pk, **scope}
                    self.assertEqual(self.client.post(self.url, direct, format='json').status_code, 404)
                    self.assertEqual(self.client.post(self.url, scoped, format='json').status_code, 404)
                assignment = self.client.post(self.url, {'action': 'assignment'}, format='json')
                self.assertEqual(assignment.data, {'assignment': None})
                response = self.client.post(self.url, go, format='json')
                self.assertEqual(response.status_code, 200, response.data)
                self.assertEqual(response.data, {'status': 'no_match', 'assignment': None})
                distrust.delete()

    def test_checklist_keeps_authorized_total_when_sources_change(self):
        other_group = TgGroup.objects.create(chat_id=-492, title='Other pilot', type='group')
        other_host = User.objects.create_user(username='other-host')
        Profile.objects.create(user=other_host, latitude=1, longitude=2)
        Oauth.objects.create(user=other_host, provider=Oauth.PROVIDER_TELEGRAM, uid='3').groups.add(other_group)
        other_event = MeetupEvent.objects.create(
            group=other_group, owner=other_host, address='Other', latitude=1, longitude=2, approved=True, enabled=True,
        )
        own_event = MeetupEvent.objects.create(
            group=self.group, owner=self.actor, address='Archived', latitude=1, longitude=2, archived=True,
        )
        group_scope = {'chat_id': self.group.chat_id}
        self.assertEqual(self.client.get(self.url, group_scope).data['total_count'], 2)
        unscoped_mine = self.client.get(self.url, {'action': 'mine'}).data
        self.assertEqual(unscoped_mine['total_count'], 1)
        self.assertEqual([event['id'] for event in unscoped_mine['events']], [own_event.pk])

        checklist = {**group_scope, 'filters': '1'}
        for selected, event_ids in (
            ({'scope': 'source'}, [self.event.pk]),
            ({'scope': 'custom', 'sources': 'all'}, [self.event.pk, other_event.pk]),
            ({'scope': 'custom', 'sources': ''}, []),
        ):
            with self.subTest(selected=selected):
                response = self.client.get(self.url, {**checklist, **selected})
                self.assertEqual(response.status_code, 200, response.data)
                self.assertEqual(response.data['total_count'], 3)
                self.assertEqual([event['id'] for event in response.data['events']], event_ids)

        response = self.client.get(self.url, {**checklist, 'scope': 'custom', 'group_ids': other_group.chat_id})
        self.assertEqual(response.status_code, 403, response.data)
