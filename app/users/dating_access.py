from django.db.models import Q

from .meetups import MeetupsAPI
from .models import MeetupEvent, MeetupPersonMark, MeetupPlaceMark


def visible_events(user):
    visibility = MeetupsAPI()
    return MeetupEvent.objects.filter(
        enabled=True, owner__is_active=True, owner__profile__owner__isnull=True,
    ).exclude(archived=True).exclude(owner_id__in=visibility.rental_mistrust_owner_ids(user)).exclude(
        pk__in=MeetupPlaceMark.objects.filter(user=user, excluded=True).values('event_id'),
    ).select_related('datingevening')


def people_allow_each_other(first_user, second_user):
    if second_user.pk in MeetupsAPI().rental_mistrust_owner_ids(first_user):
        return False
    return not MeetupPersonMark.objects.filter(excluded=True).filter(
        Q(user=first_user, target=second_user) | Q(user=second_user, target=first_user),
    ).exists()
