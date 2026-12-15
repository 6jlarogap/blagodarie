from django.urls import path

from .dating_game_api import DatingGameAPI

from .dating import (
    DatingBotInviteAPI, DatingEventAPI, DatingEventsAPI, DatingInviteAPI, DatingInvitePreviewAPI, DatingSettingsAPI,
)


urlpatterns = [
    path('lobby/', DatingGameAPI.as_view()),
    path('settings/', DatingSettingsAPI.as_view()),
    path('invite/', DatingInviteAPI.as_view()),
    path('invite/bot/', DatingBotInviteAPI.as_view()),
    path('invite/<slug:start_param>/', DatingInvitePreviewAPI.as_view()),
    path('events/', DatingEventsAPI.as_view()),
    path('events/<slug:event_id>/', DatingEventAPI.as_view()),
]
