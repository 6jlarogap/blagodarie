from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import TestCase
from django.utils import timezone as django_timezone
from rest_framework.test import APIClient

from .evening import expiration
from .models import EveningPoint, Oauth, Profile, TgGroup


class EveningTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.user = User.objects.create_user(username='evening-user', first_name='User')
        self.profile = Profile.objects.create(user=self.user, latitude=10, longitude=20)
        self.group = TgGroup.objects.create(chat_id=-123, title='Group', type='group')
        self.oauth = Oauth.objects.create(user=self.user, provider=Oauth.PROVIDER_TELEGRAM, uid='evening-user')
        self.oauth.groups.add(self.group)
        self.client.force_authenticate(self.user)
        self.url = '/api/group/evening/'

    def test_membership_and_input(self):
        self.oauth.groups.clear()
        for method in ('get', 'put', 'delete'):
            call = getattr(self.client, method)
            self.assertEqual(call(self.url, {'chat_id': -123}, format='json').status_code, 403)
        self.oauth.groups.add(self.group)
        self.assertEqual(self.client.put(self.url, {'chat_id': -123, 'latitude': True, 'longitude': 1}, format='json').status_code, 400)
        with patch('users.evening.timezone_finder') as finder:
            finder.return_value.timezone_at.return_value = None
            self.assertEqual(self.client.put(self.url, {'chat_id': -123, 'latitude': 1, 'longitude': 2}, format='json').status_code, 422)

    def test_upsert_list_expiry_and_profile_unchanged(self):
        with patch('users.evening.timezone_finder') as finder:
            finder.return_value.timezone_at.return_value = 'Europe/Berlin'
            for lat in (1, 3):
                result = self.client.put(self.url, {'chat_id': -123, 'latitude': lat, 'longitude': 2, 'label': 'Cafe'}, format='json')
                self.assertEqual(result.status_code, 200)
            self.assertEqual(EveningPoint.objects.count(), 1)
            self.assertEqual(result.data['latitude'], 3)
            self.profile.refresh_from_db()
            self.assertEqual((self.profile.latitude, self.profile.longitude), (10, 20))
            other = User.objects.create_user(username='removed')
            EveningPoint.objects.create(group=self.group, user=other, latitude=1, longitude=2,
                                        timezone='UTC', expires_at=django_timezone.now() + timedelta(days=1))
            listed = self.client.get(self.url, {'chat_id': -123}).data
            self.assertIn('server_time', listed)
            self.assertEqual([p['user_id'] for p in listed['points']], [self.user.pk])
            EveningPoint.objects.filter(user=self.user).update(expires_at=django_timezone.now() - timedelta(seconds=1))
            self.assertEqual(self.client.get(self.url, {'chat_id': -123}).data['points'], [])
            self.assertEqual(self.client.delete(self.url, {'chat_id': -123}, format='json').status_code, 204)
            self.assertFalse(EveningPoint.objects.filter(user=self.user).exists())

    def test_next_calendar_midnight_including_dst(self):
        self.assertEqual(expiration(datetime(2026, 3, 29, 0, 30, tzinfo=timezone.utc), 'Europe/Berlin'),
                         datetime(2026, 3, 29, 22, tzinfo=timezone.utc))
        self.assertEqual(expiration(datetime(2026, 10, 25, 0, 30, tzinfo=timezone.utc), 'Europe/Berlin'),
                         datetime(2026, 10, 25, 23, tzinfo=timezone.utc))
