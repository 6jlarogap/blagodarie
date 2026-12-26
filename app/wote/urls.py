from django.urls import path, re_path
from . import live_views, telegram_video_chat, views

from . import live_participants

urlpatterns = [
    path('api/video-vote/telegram-chat/', telegram_video_chat.telegram_video_chat),
    path('api/video-vote/events/', live_views.create_event),
    path('api/video-vote/setup/<uuid:launch_id>/<str:youtube_id>/', live_views.setup_youtube_event),
    path('api/video-vote/events/<uuid:public_id>/', live_views.live_app),
    path('api/video-vote/events/<uuid:public_id>/snapshot/', live_views.event_snapshot),
    path('api/video-vote/events/<uuid:public_id>/start/', live_views.start_event),
    path('api/video-vote/events/<uuid:public_id>/close/', live_views.close_event),
    path('api/video-vote/events/<uuid:public_id>/recording-consent/', live_views.recording_consent),
    path('api/video-vote/events/<uuid:public_id>/participants/', live_participants.participants),
    path('api/video-vote/events/<uuid:public_id>/votes/', live_views.cast_vote),
    path('api/video-vote/events/<uuid:public_id>/votes/<int:second>/', live_views.cancel_vote),
    path('api/video-vote/events/<uuid:public_id>/transcript/', live_views.import_transcript),
    re_path(r'^api/wote/vote/?$', views.api_wote_vote),
    re_path(r'^api/wote/vote/sums/?$', views.api_wote_vote_sums),
    re_path(r'^api/wote/vote/graph/?$', views.api_wote_vote_graph),
    re_path(r'^api/wote/vote/my/?$', views.api_wote_vote_my),
]
