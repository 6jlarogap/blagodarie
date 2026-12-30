#!/usr/bin/python3 -I
"""Emit aggregate diagnostics for one bounded UTC log window."""

import gzip
import json
import os
import re
import runpy
import selectors
import stat
import subprocess
import sys
import time
import zlib
from collections import Counter
from datetime import datetime, timezone
from zoneinfo import ZoneInfo


ORIGINAL = '/usr/local/libexec/doverabot-http-diagnostics.http-original'
WINDOW = 11 * 60
SCAN_LIMIT = 64 * 1024 * 1024
LINE_LIMIT = 16 * 1024
ENTRY_LIMIT = 1024
LOCAL = ZoneInfo('Europe/Berlin')
QUERY = re.compile(rb'[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z\n')
ROTATION = rb'(?:[.-][0-9][0-9._-]*)?(?:\.gz)?'
FILES = (
    ('nginx_access', '/var/log/nginx', rb'access\.log' + ROTATION),
    ('nginx_error', '/var/log/nginx', rb'error\.log' + ROTATION),
    ('app_files', '/var/log/doverabot/app', rb'[^/]+\.log' + ROTATION),
    ('bot_files', '/var/log/doverabot/bot', rb'[^/]+\.log' + ROTATION),
)
UNITS = (
    'blagodarie-gunicorn.service',
    'telegram-bot.service',
    'nginx.service',
    'doverabot-rental-stt.service',
    'doverabot-rental-llm-extractor.service',
)
ACCESS = re.compile(
    rb'^[^\r\n]*?\[([0-9]{2})/([A-Za-z]{3})/([0-9]{4}):'
    rb'([0-9:]{8}) ([+-][0-9]{4})\] "([^ "]+) ([^ "]+) HTTP/[0-9.]+'
    rb'" ([1-5][0-9]{2})(?: |\r?\n|$)'
)
MONTHS = dict(zip(b'Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec'.split(), range(1, 13)))
TIMESTAMP = re.compile(
    rb'^\[?([0-9]{4}[-/][0-9]{2}[-/][0-9]{2}[T ][0-9]{2}:[0-9]{2}:[0-9]{2}'
    rb'(?:[.,][0-9]{1,6})?(?:\s?(?:Z|[+-][0-9]{2}:?[0-9]{2}))?)'
)
JOURNAL_TIME = re.compile(rb'^([0-9]{1,12})\.[0-9]{6} ')
METHODS = frozenset(b'GET HEAD POST PUT PATCH DELETE OPTIONS CONNECT TRACE'.split())
SEVERITY = (
    ('critical', re.compile(rb'\b(?:emerg|alert|critical|crit|fatal)\b', re.I)),
    ('error', re.compile(rb'\b(?:error|exception|traceback)\b', re.I)),
    ('warning', re.compile(rb'\b(?:warning|warn)\b', re.I)),
)
TIMEOUT = re.compile(rb'\b(?:timeout|timed out|deadline exceeded)\b', re.I)
DIRECTORY_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
FILE_FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK


def parse_line(source, line, route_label):
    if source == 'nginx_access':
        match = ACCESS.match(line)
        if not match:
            return None
        day, month, year, clock, offset, method, target, status = match.groups()
        try:
            stamp = datetime.fromisoformat(
                f'{int(year):04d}-{MONTHS[month]:02d}-{int(day):02d}'
                f'T{clock.decode("ascii")}{offset.decode("ascii")}'
            )
        except (ValueError, KeyError):
            return None
        path = target.split(b'?', 1)[0].split(b'#', 1)[0]
        return int(stamp.timestamp()), (
            'http', method.decode('ascii') if method in METHODS else 'OTHER',
            route_label(path), int(status),
        )

    if source in UNITS:
        match = JOURNAL_TIME.match(line)
        if not match:
            return None
        second = int(match[1])
    else:
        match = TIMESTAMP.match(line)
        if not match:
            return None
        try:
            stamp = datetime.fromisoformat(
                match[1].decode('ascii').replace('/', '-').replace(',', '.').replace(' ', 'T', 1)
                .replace(' ', '').replace('Z', '+00:00')
            )
        except ValueError:
            return None
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=LOCAL)
        second = int(stamp.timestamp())

    message = line[match.end():]
    severity = next((name for name, pattern in SEVERITY if pattern.search(message)), 'other')
    return second, ('timeout' if TIMEOUT.search(message) else 'event', severity)


def add_line(source, line, start, route_label, coverage, counts):
    parsed = parse_line(source, line, route_label)
    if parsed is None:
        coverage['unparsed'] += 1
        return
    second, dimensions = parsed
    if start <= second < start + WINDOW:
        key = (second, source, *dimensions)
        if len(counts) >= 50000 and key not in counts:
            coverage['truncated'] = True
            return
        counts[key] += 1
        coverage['matched'] += 1


def open_directory(path):
    fd = os.open('/', DIRECTORY_FLAGS)
    try:
        for component in path.strip('/').split('/'):
            child = os.open(component, DIRECTORY_FLAGS, dir_fd=fd)
            os.close(fd)
            fd = child
        return fd
    except BaseException:
        os.close(fd)
        raise


def safe_stat(info):
    return stat.S_ISREG(info.st_mode) and info.st_nlink == 1


def scan_files(source, path, pattern, start, route_label, coverage, counts):
    deadline = time.monotonic() + 5
    source_limit = 3 * SCAN_LIMIT
    compressed_bytes = 0

    class GzipInput:
        def __init__(self, raw):
            self.raw = raw
            self.bytes_read = 0

        def read(self, size):
            nonlocal compressed_bytes
            limit = min(SCAN_LIMIT - self.bytes_read, source_limit - compressed_bytes)
            if limit <= 0 or time.monotonic() >= deadline:
                raise TimeoutError
            chunk = self.raw.read(limit if size < 0 else min(size, limit))
            self.bytes_read += len(chunk)
            compressed_bytes += len(chunk)
            return chunk

    try:
        directory = open_directory(path)
    except FileNotFoundError:
        coverage['missing'] = True
        return
    except OSError:
        coverage['errors'] += 1
        return
    try:
        candidates = []
        with os.scandir(directory) as entries:
            for index, entry in enumerate(entries):
                if index == ENTRY_LIMIT or time.monotonic() >= deadline:
                    coverage['truncated'] = True
                    break
                if not re.fullmatch(pattern, os.fsencode(entry.name)):
                    continue
                try:
                    before = entry.stat(follow_symlinks=False)
                except OSError:
                    coverage['errors'] += 1
                    continue
                if not safe_stat(before):
                    coverage['skipped'] += 1
                    continue
                mtime = before.st_mtime
                older = mtime < start
                candidates.append((older, -mtime if older else mtime, entry.name, before))
        coverage['missing'] = not (
            candidates or coverage['truncated'] or coverage['skipped'] or coverage['errors']
        )
        for _, _, name, before in sorted(candidates):
            remaining = source_limit - coverage['bytes']
            if remaining <= 0 or time.monotonic() >= deadline:
                coverage['truncated'] = True
                break
            remaining = min(SCAN_LIMIT, remaining)
            try:
                fd = os.open(name, FILE_FLAGS, dir_fd=directory)
                with os.fdopen(fd, 'rb') as raw:
                    after = os.fstat(raw.fileno())
                    if not safe_stat(after) or not os.path.samestat(before, after):
                        coverage['skipped'] += 1
                        continue
                    coverage['files'] += 1
                    if name.endswith('.gz'):
                        with gzip.GzipFile(fileobj=GzipInput(raw)) as stream:
                            scan_lines(stream, remaining, source, start, route_label, coverage, counts, deadline)
                    else:
                        scan_lines(raw, remaining, source, start, route_label, coverage, counts, deadline)
            except TimeoutError:
                coverage['truncated'] = True
            except (OSError, EOFError, zlib.error):
                coverage['errors'] += 1
    except OSError:
        coverage['errors'] += 1
    finally:
        os.close(directory)


def scan_lines(stream, remaining, source, start, route_label, coverage, counts, deadline):
    skipping = False
    while remaining and time.monotonic() < deadline:
        line = stream.readline(min(LINE_LIMIT + 1, remaining))
        if not line:
            return remaining
        remaining -= len(line)
        # Account as bytes are read even if gzip later reports corrupt data.
        coverage['bytes'] += len(line)
        if skipping or len(line) > LINE_LIMIT:
            coverage['unparsed'] += not skipping
            skipping = not line.endswith(b'\n')
        elif line.endswith(b'\n') or remaining:
            add_line(source, line, start, route_label, coverage, counts)
    coverage['truncated'] = True
    return 0


def scan_journal(source, start, route_label, coverage, counts):
    command = [
        '/usr/bin/journalctl', '--no-pager', '--quiet', '--output=short-unix',
        '--unit', source, '--since', f'@{start}', '--until', f'@{start + WINDOW}',
    ]
    try:
        with subprocess.Popen(
            command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            env={'PATH': '/usr/bin:/bin', 'LC_ALL': 'C', 'TZ': 'UTC'},
        ) as process:
            deadline = time.monotonic() + 8
            try:
                with selectors.DefaultSelector() as selector:
                    selector.register(process.stdout, selectors.EVENT_READ)
                    pending = b''
                    skipping = False
                    while selector.select(max(0, deadline - time.monotonic())):
                        if time.monotonic() >= deadline or coverage['bytes'] >= SCAN_LIMIT:
                            break
                        chunk = os.read(process.stdout.fileno(), min(65536, SCAN_LIMIT - coverage['bytes']))
                        if not chunk:
                            if process.wait(timeout=max(0, deadline - time.monotonic())):
                                coverage['errors'] += 1
                            return
                        coverage['bytes'] += len(chunk)
                        *lines, tail = (pending + chunk).split(b'\n')
                        for line in lines:
                            if skipping or len(line) > LINE_LIMIT:
                                coverage['unparsed'] += not skipping
                            else:
                                add_line(source, line, start, route_label, coverage, counts)
                            skipping = False
                        if len(tail) > LINE_LIMIT:
                            coverage['unparsed'] += not skipping
                            skipping = True
                        pending = b'' if skipping else tail
            except subprocess.TimeoutExpired:
                pass
            finally:
                if process.poll() is None:
                    process.kill()
            coverage['truncated'] = True
    except OSError:
        coverage['errors'] += 1


def summarize(start, route_label):
    counts = Counter()
    coverage = {
        source: dict(files=0, bytes=0, missing=False, skipped=0, errors=0,
                     truncated=False, unparsed=0, matched=0)
        for source in [*(item[0] for item in FILES), *UNITS]
    }
    for source, path, pattern in FILES:
        scan_files(source, path, pattern, start, route_label, coverage[source], counts)
    for source in UNITS:
        scan_journal(source, start, route_label, coverage[source], counts)
    return {
        'window_start_utc': utc(start),
        'window_end_exclusive_utc': utc(start + WINDOW),
        'coverage': coverage,
        'counts': [[utc(second), source, *dimensions, count]
                   for (second, source, *dimensions), count in sorted(counts.items())],
    }


def utc(second):
    return datetime.fromtimestamp(second, timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def read_query(fd):
    if os.isatty(fd):
        return b''
    pending = b''
    deadline = time.monotonic() + 2
    with selectors.PollSelector() as selector:
        selector.register(fd, selectors.EVENT_READ)
        while len(pending) <= 21 and not pending.endswith(b'\n'):
            if not selector.select(max(0, deadline - time.monotonic())):
                return None
            chunk = os.read(fd, 22 - len(pending))
            if not chunk:
                break
            pending += chunk
    return pending


def main():
    if len(sys.argv) != 1:
        return 2
    query = read_query(sys.stdin.fileno())
    if query == b'':
        return runpy.run_path(ORIGINAL)['main']()
    if query is None or not QUERY.fullmatch(query):
        return 2
    try:
        start = int(datetime.strptime(query.decode('ascii').strip(), '%Y-%m-%dT%H:%M:%SZ')
                    .replace(tzinfo=timezone.utc).timestamp())
        utc(start + WINDOW)
    except (ValueError, OverflowError):
        return 2
    legacy = runpy.run_path(ORIGINAL)
    print(json.dumps(summarize(start, legacy['route_label']), separators=(',', ':')))
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except Exception:
        sys.exit('diagnostics unavailable')
