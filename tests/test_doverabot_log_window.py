import gzip
import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from deploy import doverabot_log_window as diagnostics


START = int(datetime(2026, 12, 30, 3, 55, tzinfo=timezone.utc).timestamp())
ACCESS = (
    b'192.0.2.1 - sensitive-name [30/Dec/2026:04:%s +0100] '
    b'"%s /api/auth?token=hidden-value HTTP/1.1" %s 128 '
    b'"https://example.test/secret" "hidden-cookie"\n'
)


def route(path):
    return '/api/auth' if path == b'/api/auth' else '/:path'


class LogWindowTest(unittest.TestCase):
    def test_rotation_time_limits_and_redaction(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / 'access.log').write_bytes(
                ACCESS % (b'54:59', b'POST', b'401')
                + ACCESS % (b'55:00', b'POST', b'403')
            )
            (root / 'access.log.1').write_bytes(ACCESS % (b'55:01', b'hidden-method', b'502'))
            with gzip.open(root / 'access.log.2.gz', 'wb') as stream:
                stream.write(
                    ACCESS % (b'59:59', b'POST', b'200')
                    + ACCESS.replace(b'04:%s', b'05:%s') % (b'06:00', b'POST', b'200')
                )
            (root / 'access.log.3.gz').write_bytes(b'hidden-gzip-error')
            (root / 'access.log.4').symlink_to(root / 'access.log')
            (root / 'other.log').write_bytes(ACCESS % (b'55:00', b'POST', b'200'))
            os.link(root / 'other.log', root / 'access.log.5')
            os.mkfifo(root / 'access.log.6')
            files = (('nginx_access', folder, rb'access\.log' + diagnostics.ROTATION),)
            with patch.object(diagnostics, 'FILES', files), patch.object(diagnostics, 'UNITS', ()):
                summary = diagnostics.summarize(START, route)

        self.assertEqual(summary['window_end_exclusive_utc'], '2026-12-30T04:06:00Z')
        self.assertEqual(
            summary['counts'],
            [
                ['2026-12-30T03:55:00Z', 'nginx_access', 'http', 'POST', '/api/auth', 403, 1],
                ['2026-12-30T03:55:01Z', 'nginx_access', 'http', 'OTHER', '/api/auth', 502, 1],
                ['2026-12-30T03:59:59Z', 'nginx_access', 'http', 'POST', '/api/auth', 200, 1],
            ],
        )
        coverage = summary['coverage']['nginx_access']
        self.assertEqual((coverage['matched'], coverage['skipped'], coverage['errors']), (3, 3, 1))
        self.assertFalse(coverage['truncated'])
        output = json.dumps(summary)
        for secret in ('192.0.2.1', 'sensitive-name', 'hidden', 'example.test', 'access.log'):
            self.assertNotIn(secret, output)

    def test_error_events_and_directory_symlink(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / 'error.log').write_bytes(
                b'2026/12/30 04:55:00 [error] upstream timed out, client: 192.0.2.1\n'
                b'hidden-garbage\n'
            )
            (root / 'alias').symlink_to(root, target_is_directory=True)
            files = (
                ('nginx_error', folder, rb'error\.log'),
                ('app_files', str(root / 'alias'), rb'error\.log'),
            )
            with patch.object(diagnostics, 'FILES', files), patch.object(diagnostics, 'UNITS', ()):
                summary = diagnostics.summarize(START, route)
        self.assertEqual(
            summary['counts'], [['2026-12-30T03:55:00Z', 'nginx_error', 'timeout', 'error', 1]]
        )
        self.assertEqual(summary['coverage']['nginx_error']['unparsed'], 1)
        self.assertEqual(summary['coverage']['app_files']['errors'], 1)

    def test_journal_and_query_protocol(self):
        self.assertEqual(
            diagnostics.parse_line(
                diagnostics.UNITS[0], f'{START}.012345 host hidden error'.encode(), route
            ),
            (START, ('event', 'error')),
        )
        for bad in (b'2026-12-30T03:55:00Z\x00\n', b'2026-02-31T03:55:00Z\n', b'hidden-value\n'):
            result = subprocess.run(
                [sys.executable, '-I', diagnostics.__file__], input=bad,
                capture_output=True, timeout=3, check=False,
            )
            self.assertEqual((result.returncode, result.stdout, result.stderr), (2, b'', b''))


if __name__ == '__main__':
    unittest.main()
