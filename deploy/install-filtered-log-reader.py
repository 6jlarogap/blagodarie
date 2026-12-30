#!/usr/bin/python3
"""Emit the fixed doverabot.ru filtered log reader installer on stdout."""

import hashlib
import sys
from pathlib import Path


ORIGINAL_SHA256 = "22a7d4c40fb7ebdc6080639175fe7e4770db60b1f2bb83e1abbc2599e04ef021"

LAUNCHER = r'''#!/bin/bash
set -euo pipefail
export PATH=/usr/bin:/bin
umask 077

if (( $# != 0 || EUID == 0 )) || [[ "$(/usr/bin/hostname)" != doverabot.ru ]]; then
    printf '%s\n' 'Run this installer as the invoking user on doverabot.ru with no arguments.' >&2
    exit 1
fi

directory=$(/usr/bin/dirname -- "$0")
cd -P -- "$directory"
if [[ "$PWD" != /tmp/* || "$(/usr/bin/stat -c '%u:%a' -- .)" != "$EUID:700" ]]; then
    printf '%s\n' 'The installer requires a private invoking-user directory under /tmp.' >&2
    exit 1
fi

set -o noclobber
exec 3>filtered-summary.txt
trap '/usr/bin/rm -f -- filtered-summary.txt' EXIT
result=$(/usr/bin/sudo /usr/bin/python3 -I -B - 3>&- <<'DOVERABOT_INSTALLER'
'''

INSTALLER = r'''
import fcntl
import hashlib
import json
import os
import signal
import socket
import stat
import subprocess
import sys
import tempfile
from pathlib import Path


DIRECTORY = Path("/usr/local/libexec")
HELPER = "doverabot-http-diagnostics"
BACKUP = HELPER + ".http-original"
ENVIRONMENT = {"PATH": "/usr/bin:/bin", "LANG": "C", "LC_ALL": "C"}
START = "2026-12-30T03:55:00Z"


def require(condition):
    if not condition:
        raise ValueError("installation check failed")


def trusted_directory(directory):
    for path in (*reversed(directory.parents), directory):
        info = path.lstat()
        require(stat.S_ISDIR(info.st_mode) and info.st_uid == 0 and not info.st_mode & 0o022)


def digest(path):
    info = path.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_uid == 0 and stat.S_IMODE(info.st_mode) == 0o755)
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify(target):
    legacy = subprocess.run(
        [str(target)], input=b"", stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        check=True, timeout=30, env=ENVIRONMENT,
    )
    require(legacy.stdout.startswith(b"Current nginx access.log, last 4 MiB, combined format"))
    window = subprocess.run(
        [str(target)], input=(START + "\n").encode("ascii"), stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL, check=True, timeout=90, env=ENVIRONMENT,
    )
    return verified_summary(window.stdout)


def verified_summary(output):
    import runpy
    from datetime import datetime

    end = "2026-12-30T04:06:00Z"
    sources = {
        "nginx_access", "nginx_error", "app_files", "bot_files",
        "blagodarie-gunicorn.service", "telegram-bot.service", "nginx.service",
        "doverabot-rental-stt.service", "doverabot-rental-llm-extractor.service",
    }
    metrics = {"files", "bytes", "skipped", "errors", "unparsed", "matched"}
    flags = {"missing", "truncated"}
    methods = {"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "CONNECT", "TRACE", "OTHER"}
    severities = {"critical", "error", "warning", "other"}
    legacy = runpy.run_path(str(DIRECTORY / BACKUP))
    routes = (
        {route.decode("ascii") for route in legacy["LITERAL_ROUTES"]}
        | {prefix.decode("ascii") + "/:path" for prefix in legacy["PATH_PREFIXES"]}
        | {label for pattern, label in legacy["ROUTE_TEMPLATES"]}
        | {"/:path"}
    )

    summary = json.loads(output)
    require(type(summary) is dict and summary.keys() == {
        "window_start_utc", "window_end_exclusive_utc", "coverage", "counts",
    })
    require(summary["window_start_utc"] == START and summary["window_end_exclusive_utc"] == end)
    coverage = summary["coverage"]
    require(type(coverage) is dict and coverage.keys() == sources)
    for stats in coverage.values():
        require(type(stats) is dict and stats.keys() == (metrics | flags))
        require(all(type(stats[key]) is int and stats[key] >= 0 for key in metrics))
        require(all(type(stats[key]) is bool for key in flags))

    require(type(summary["counts"]) is list)
    for row in summary["counts"]:
        require(type(row) is list and len(row) in (5, 7))
        timestamp, source, kind = row[:3]
        require(type(timestamp) is str and START <= timestamp < end)
        require(datetime.strptime(timestamp, "%Y-%m-%dT%H:%M:%SZ").strftime("%Y-%m-%dT%H:%M:%SZ") == timestamp)
        require(source in sources and type(row[-1]) is int and row[-1] > 0)
        if kind == "http":
            require(len(row) == 7 and row[3] in methods and row[4] in routes)
            require(type(row[5]) is int and 100 <= row[5] <= 599)
        else:
            require(len(row) == 5 and kind in ("event", "timeout") and row[3] in severities)
    return json.dumps(summary, separators=(",", ":"), sort_keys=True)


def install(directory, directory_fd):
    target = directory / HELPER
    backup = directory / BACKUP
    require(digest(target) == ORIGINAL_SHA256)
    try:
        os.link(target, backup, follow_symlinks=False)
    except FileExistsError:
        pass
    require(digest(backup) == ORIGINAL_SHA256)
    os.fsync(directory_fd)

    fd, filename = tempfile.mkstemp(prefix=".doverabot-http-diagnostics-", dir=directory)
    staging = Path(filename)
    rollback = False
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(PAYLOAD)
            stream.flush()
            os.fchmod(stream.fileno(), 0o755)
            os.fsync(stream.fileno())
        require(digest(staging) == PAYLOAD_SHA256)
        rollback = True
        os.replace(staging, target)
        os.fsync(directory_fd)
        require(digest(target) == PAYLOAD_SHA256)
        print(verify(target), flush=True)
    except BaseException:
        if rollback:
            try:
                # Preserve a verified copy if restoration itself fails.
                require(digest(backup) == ORIGINAL_SHA256)
                current = digest(target)
                require(current in (ORIGINAL_SHA256, PAYLOAD_SHA256))
                if current == PAYLOAD_SHA256:
                    os.link(backup, staging, follow_symlinks=False)
                    os.replace(staging, target)
                os.fsync(directory_fd)
                require(digest(target) == ORIGINAL_SHA256)
            except BaseException:
                raise SystemExit("Filtered log reader rollback could not be verified. Stop and inspect the protected files.") from None
            raise SystemExit("Filtered log reader verification failed. The original helper was verified after rollback.") from None
        raise
    finally:
        staging.unlink(missing_ok=True)


def interrupted(signum, frame):
    raise InterruptedError


def main():
    require(len(sys.argv) == 1 and os.geteuid() == 0 and socket.gethostname() == "doverabot.ru")
    os.umask(0o077)
    trusted_directory(DIRECTORY)
    signal.signal(signal.SIGTERM, interrupted)
    signal.signal(signal.SIGHUP, interrupted)
    fd = os.open(DIRECTORY, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        install(DIRECTORY, fd)
    finally:
        os.close(fd)


if __name__ == "__main__":
    try:
        main()
    except (Exception, KeyboardInterrupt):
        sys.exit("Filtered log reader installation stopped before replacement.")
'''

LAUNCHER_END = r'''DOVERABOT_INSTALLER
)
printf '%s\n' "$result" >&3
exec 3>&-
trap - EXIT
printf '%s\n' "$result"
'''


def main():
    if len(sys.argv) != 1:
        sys.exit("This generator takes no arguments.")
    directory = Path(__file__).resolve().parent
    original = (directory / "doverabot-http-diagnostics").read_bytes()
    if hashlib.sha256(original).hexdigest() != ORIGINAL_SHA256:
        sys.exit("The retained diagnostics helper has an unexpected digest.")
    payload = (directory / "doverabot_log_window.py").read_bytes()
    if not payload.startswith(b"#!/usr/bin/python3 -I\n"):
        sys.exit("The filtered log reader requires an isolated Python shebang.")
    compile(payload, "doverabot_log_window.py", "exec")
    assignments = (
        f"ORIGINAL_SHA256 = {ORIGINAL_SHA256!r}\n"
        f"PAYLOAD_SHA256 = {hashlib.sha256(payload).hexdigest()!r}\n"
        f"PAYLOAD = {payload!r}\n"
    )
    compile(assignments + INSTALLER, "filtered-log-reader-installer", "exec")
    sys.stdout.write(LAUNCHER + assignments + INSTALLER + LAUNCHER_END)


if __name__ == "__main__":
    main()
