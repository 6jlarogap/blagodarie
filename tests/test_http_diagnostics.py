import runpy
import unittest
from pathlib import Path


summarize = runpy.run_path(str(Path(__file__).resolve().parents[1] / "deploy/doverabot-http-diagnostics"))["summarize"]


def request(target, *, method=b"GET", status=b"200", minute=b"01", month=b"Dec"):
    return (
        b'127.0.0.1 - - [21/' + month + b'/2026:09:' + minute + b':02 +0100] "'
        + method + b' ' + target + b' HTTP/2.0" ' + status + b' 42 "-" "agent"'
    )


class HttpDiagnosticsTests(unittest.TestCase):
    def test_project_routes_and_private_segments(self):
        examples = {
            b"/?private": "/",
            b"/graph/": "/graph",
            b"/offer/": "/offer",
            b"/auth/telegram/?private": "/auth/telegram",
            b"/api/auth/telegram?private": "/api/auth/telegram",
            b"/api/group/map/": "/api/group/map",
            b"/api/group/map/live/": "/api/group/map/live",
            b"/api/tg_message/list/": "/api/tg_message/list",
            b"/api/service/participant-point": "/api/service/participant-point",
            b"/api/wote/vote/my/": "/api/wote/vote/my",
            b"/admin/merge_symptoms/": "/admin/merge_symptoms",
            b"/api/group/evening/dating/invite/bot/": "/api/group/evening/dating/invite/bot",
            b"/api/group/evening/dating/events/private/": "/api/group/evening/dating/events/:id",
            b"/api/video-vote/events/private/votes/42/?private": "/api/video-vote/events/:id/votes/:second",
            b"/api/vpn/subscription/private": "/api/vpn/subscription/:token",
            b"/api/rental/media/314/thumbnail": "/api/rental/media/:id/thumbnail",
            b"/api/oauth/callback/private": "/api/oauth/callback/:provider",
            b"/t/private/": "/t/:id",
            b"/test/goto/private/link/": "/test/goto/:token/link",
            b"/admin/app/users/private/change/?private": "/admin/:path",
            b"/assets/private/logo.svg": "/assets/:path",
            b"/common/private.js": "/common/:path",
            b"/static/private.css": "/static/:path",
            b"/media/%2Fprivate/photo.jpg": "/media/:path",
            b"/thumb/private.png": "/thumb/:path",
            b"/arbitrary/private?private": "/:path",
        }
        counts, latest = summarize(request(path) for path in examples)
        self.assertEqual(counts, {(route, 200): 1 for route in examples.values()})
        self.assertEqual(set(latest.values()), {"21/Dec/2026:09:01 +0100"})

    def test_aggregation_and_malformed_records(self):
        counts, latest = summarize([
            request(b"/api/group/map?secret=first"),
            request(b"/api/group/map/?secret=second", method=b"OPTIONS", minute=b"02"),
            request(b"/api/group/map", status=b"503", minute=b"03"),
            request(b"/invalid quote", minute=b"04"),
            request(b"/bad-status", status=b"000"),
            request(b"/bad-month", month=b"XYZ"),
            b"malformed",
        ])
        self.assertEqual(counts, {("/api/group/map", 200): 2, ("/api/group/map", 503): 1})
        self.assertEqual(latest, {
            ("/api/group/map", 200): "21/Dec/2026:09:02 +0100",
            ("/api/group/map", 503): "21/Dec/2026:09:03 +0100",
        })
