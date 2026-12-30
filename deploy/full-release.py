#!/usr/bin/env python3
"""Apply a reviewed BASE..TARGET delta to the rescued runtime tree."""
import base64
import hashlib
import importlib.util
import json
import os
from pathlib import Path, PurePosixPath
import posixpath
import pwd
import re
import secrets
import stat
import subprocess
import sys
import tempfile

ROOT = Path('/home/vdrzd/projects/blagodarie')
RUNTIME = Path('/opt/doverabot/releases/migration-20261109-k')
BACKUPS = Path('/var/backups/blagodarie-project-release')
MINIAPP_HELPER = (
    Path('/usr/local/libexec/blagodarie-miniapp-release.py')
    if Path(__file__).name == 'blagodarie-full-release.py'
    else Path(__file__).with_name('miniapp-release.py')
)
APP_PYTHON = '/var/lib/doverabot-restore/dependencies.8xbdMYko/venvs/app/bin/python'
RELEASE_MIGRATIONS = {
    ('users', '0074_meetups'): '0073_group_offer_interest',
    ('users', '0075_meetup_optional_group'): '0074_meetups',
    ('users', '0076_meetup_event_management'): '0075_meetup_optional_group',
    ('users', '0077_meetup_suggestions_and_public_id'): '0076_meetup_event_management',
    ('users', '0078_dating_evening'): '0077_meetup_suggestions_and_public_id',
    ('users', '0079_dating_game'): '0078_dating_evening',
    ('users', '0080_current_dating_invitation'): '0079_dating_game',
    ('users', '0081_dating_invitation_view'): '0080_current_dating_invitation',
    ('wote', '0005_live_vote'): '0004_alter_video_source',
    ('wote', '0006_telegram_video_chat'): '0005_live_vote',
    ('wote', '0007_youtube_video_vote'): '0006_telegram_video_chat',
    ('wote', '0008_live_vote_recording_consent'): '0007_youtube_video_vote',
    ('contact', '0097_trust_topic'): '0096_journal_offer_answer',
}
PRIVATE_FILES = {
    'app/app/local_settings.py', 'telegram-bot/settings_local.py',
    'telegram-bot/ENV', 'contrib/telegram-bot-2/ENV',
}
PRIVATE_DIRS = (
    '.git', '.codex', '.agents', '.aws', 'telegram-bot-api', 'audit',
    'tmp', 'cache', 'app/media', 'media', 'ENV', 'node_modules', 'references',
    'venv-app', 'venv-rental-stt', 'graphify-out', '.pytest_cache', '.vite',
)
MAP_EMBEDDED = {
    'deploy/miniapp-entry.html', 'deploy/root-map-picker.js',
    'deploy/miniapp-cache-check.js',
}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def git(*args, check=True):
    command = ['sudo', '-n', '-u', 'vdrzd', '--', 'git', '--no-replace-objects',
               '-c', f'safe.directory={ROOT}', '-C', str(ROOT), *args]
    result = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if check and result.returncode:
        raise SystemExit(result.stderr.decode(errors='replace').strip() or 'Git command failed')
    return result


def validate_revisions(base, target):
    for value in (base, target):
        if not re.fullmatch(r'[0-9a-f]{40}', value):
            raise SystemExit('Expected two full lowercase commit SHAs')
        resolved = git('rev-parse', '--verify', f'{value}^{{commit}}').stdout.decode().strip()
        if resolved != value:
            raise SystemExit('Revision must be a full commit SHA')
    if git('merge-base', '--is-ancestor', base, target, check=False).returncode:
        raise SystemExit('BASE must be an ancestor of TARGET')


def changed_paths(base, target):
    output = git('diff', '--name-only', '-z', '--no-renames', base, target).stdout
    return [os.fsdecode(path) for path in output.split(b'\0') if path]


def git_entry(revision, path):
    item = git('ls-tree', '-r', '-z', '--full-tree', revision, '--', ':(literal)' + path).stdout
    if not item:
        return None
    metadata, raw_path = item.split(b'\t', 1)
    returned_path = raw_path.split(b'\0', 1)[0]
    if os.fsdecode(returned_path) != path:
        raise SystemExit(f'Unexpected Git path for {path}')
    mode, kind, oid = metadata.split(b' ')
    if kind != b'blob' or mode not in (b'100644', b'100755', b'120000'):
        raise SystemExit(f'Unsupported tracked object: {path}')
    content = git('cat-file', 'blob', oid.decode()).stdout
    return ('link' if mode == b'120000' else 'file', content,
            0o777 if mode == b'120000' else (0o755 if mode == b'100755' else 0o644))


def excluded(path):
    parts = PurePosixPath(path).parts
    name = parts[-1] if parts else ''
    if path in PRIVATE_FILES or any(part in PRIVATE_DIRS for part in parts):
        return True
    if any(part.startswith('.') for part in parts):
        return True
    if (name in ('CODE_INDEX.md', '.DS_Store') or name.startswith('id_rsa') or
            name.endswith(('.pyc', '.pyo', '.pem', '.key', '.swp', '.swo')) or
            name.endswith('.env')):
        return True
    return False


def map_path(path):
    pure = PurePosixPath(path)
    if pure.is_absolute() or not pure.parts or any(part in ('', '.', '..') for part in pure.parts):
        raise SystemExit(f'Unsafe repository path: {path}')
    if pure.parts[:3] == ('frontend', 'app', 'static'):
        return 'source/app/static/' + '/'.join(pure.parts[3:])
    return ('static/' if pure.parts[0] == 'frontend' else 'source/') + path


def git_tree(revision):
    output = git('ls-tree', '-r', '-z', '--full-tree', revision).stdout
    entries = {}
    links = {}
    for item in output.split(b'\0'):
        if not item:
            continue
        metadata, raw_path = item.split(b'\t', 1)
        mode, kind, oid = metadata.split(b' ')
        path = os.fsdecode(raw_path)
        if kind != b'blob' or mode not in (b'100644', b'100755', b'120000'):
            raise SystemExit(f'Unsupported tracked object: {path}')
        is_link = mode == b'120000'
        entries[path] = ('link' if is_link else 'file', b'',
                         0o777 if is_link else (0o755 if mode == b'100755' else 0o644))
        if is_link:
            links[path] = git('cat-file', 'blob', oid.decode()).stdout
    for path, data in links.items():
        kind, _, mode = entries[path]
        entries[path] = (kind, data, mode)
    return entries


def validate_link(path, entries, visited=None):
    visited = set() if visited is None else visited
    if path in visited:
        raise SystemExit(f'Chained symlink loop: {path}')
    visited.add(path)
    try:
        entry = entries.get(path)
        if entry is None or entry[0] != 'link':
            return None
        link = os.fsdecode(entry[1])
        if not link or posixpath.isabs(link):
            raise SystemExit(f'Unsafe absolute or empty symlink: {path}')
        target = posixpath.normpath(posixpath.join(posixpath.dirname(path), link))
        if target == '..' or target.startswith('../') or excluded(target):
            raise SystemExit(f'Symlink targets private or escaping path: {path} -> {link}')
        if path.startswith('frontend/') and not (
                target.startswith('frontend/') or target.startswith('app/static/') or
                target.startswith('frontend/app/static/')):
            raise SystemExit(f'Frontend symlink exposes source: {path} -> {link}')
        if target in entries:
            if entries[target][0] == 'link':
                return validate_link(target, entries, visited)
            return target, False
        descendants = [name for name in entries if name.startswith(target.rstrip('/') + '/')]
        if not descendants:
            raise SystemExit(f'Symlink target is not tracked: {path} -> {link}')
        if path.startswith('frontend/') and any(
                not (name.startswith('frontend/') or name.startswith('app/static/') or
                     name.startswith('frontend/app/static/')) for name in descendants):
            raise SystemExit(f'Frontend directory symlink exposes source: {path} -> {link}')
        if any(excluded(name) for name in descendants):
            raise SystemExit(f'Symlink directory exposes private files: {path} -> {link}')
        for name in descendants:
            if entries[name][0] == 'link':
                validate_link(name, entries, visited)
        return target, True
    finally:
        visited.remove(path)


def expected_directory_members(endpoint, entries):
    root = map_path(endpoint)
    members = {}
    for name, entry in entries.items():
        if not name.startswith(endpoint.rstrip('/') + '/'):
            continue
        mapped = map_path(name)
        relative = posixpath.relpath(mapped, root)
        kind, data, _ = entry
        mapped_entry_state = mapped_entry(name, entry)
        members[relative] = {'kind': 'link' if kind == 'link' else 'file',
                             'data': mapped_entry_state['data'] if kind == 'link' else None}
        parent = posixpath.dirname(relative)
        while parent not in ('', '.'):
            members[parent] = {'kind': 'dir', 'data': None}
            parent = posixpath.dirname(parent)
    return members


def runtime_directory_members(rootfd, relative):
    fd, leaf = parent_fd(rootfd, relative)
    if fd is None:
        return set()
    try:
        try:
            directory = os.open(leaf, os.O_RDONLY | getattr(os, 'O_DIRECTORY', 0) |
                                getattr(os, 'O_NOFOLLOW', 0), dir_fd=fd)
        except FileNotFoundError:
            return set()
        except NotADirectoryError as exc:
            raise SystemExit(f'Runtime symlink target is not a directory: {relative}') from exc
    finally:
        os.close(fd)
    members = {}
    def walk(directory_fd, prefix):
        for name in os.listdir(directory_fd):
            info = os.stat(name, dir_fd=directory_fd, follow_symlinks=False)
            child_path = posixpath.join(prefix, name) if prefix else name
            if stat.S_ISDIR(info.st_mode):
                members[child_path] = {'kind': 'dir', 'data': None}
                child_fd = os.open(name, os.O_RDONLY | getattr(os, 'O_DIRECTORY', 0) |
                                   getattr(os, 'O_NOFOLLOW', 0), dir_fd=directory_fd)
                try:
                    current = os.fstat(child_fd)
                    if (current.st_dev, current.st_ino) != (info.st_dev, info.st_ino):
                        raise SystemExit(f'Runtime directory changed while reading: {relative}/{child_path}')
                    walk(child_fd, child_path)
                finally:
                    os.close(child_fd)
            elif stat.S_ISLNK(info.st_mode):
                members[child_path] = {'kind': 'link', 'data': os.fsencode(os.readlink(name, dir_fd=directory_fd))}
            elif stat.S_ISREG(info.st_mode):
                members[child_path] = {'kind': 'file', 'data': None}
            else:
                raise SystemExit(f'Unexpected directory alias member: {relative}/{child_path}')
    try:
        walk(directory, '')
    finally:
        os.close(directory)
    return members


def check_directory_alias(rootfd, endpoint, entries, alternate=None):
    runtime_path = map_path(endpoint)
    actual = runtime_directory_members(rootfd, runtime_path)
    expected = expected_directory_members(endpoint, entries)
    alternatives = [expected]
    if alternate is not None:
        alternatives.append(expected_directory_members(endpoint, alternate))
    if not any(actual == candidate for candidate in alternatives):
        raise SystemExit(f'Runtime directory alias contains untracked or missing paths: {runtime_path}')


def check_runtime_link(rootfd, path, base_tree, target_tree, base, target, changed, visited=None):
    visited = set() if visited is None else visited
    if path in visited:
        raise SystemExit(f'Runtime symlink loop: {path}')
    visited.add(path)
    try:
        directories = []
        if base_tree.get(path) is None and target_tree.get(path) is None:
            for tree in (base_tree, target_tree):
                if any(name.startswith(path.rstrip('/') + '/') for name in tree):
                    directories.append(tree)
        if directories:
            alternate = target_tree if directories[0] is base_tree else base_tree
            return check_directory_alias(rootfd, path, directories[0], alternate)
        actual = read_live(rootfd, map_path(path))
        base_entry, target_entry = base_tree.get(path), target_tree.get(path)
        if actual is None:
            if path in changed and (base_entry is None or target_entry is None):
                return
            if base_entry is None or target_entry is None:
                return
            raise SystemExit(f'Runtime symlink endpoint missing: {path}')
        for revision, tree, entry in ((base, base_tree, base_entry), (target, target_tree, target_entry)):
            if entry is None:
                continue
            if entry[0] == 'link':
                expected = mapped_entry(path, entry)
                if not same_content(actual, expected):
                    continue
                endpoint = validate_link(path, tree)
                if endpoint and endpoint[1]:
                    alternate = target_tree if tree is base_tree else base_tree
                    check_directory_alias(rootfd, endpoint[0], tree, alternate)
                elif endpoint:
                    check_runtime_link(rootfd, endpoint[0], base_tree, target_tree,
                                       base, target, changed, visited)
                return
            expected_entry = git_entry(revision, path)
            expected = mapped_entry(path, expected_entry)
            if same_content(actual, expected) and mode_allowed(actual, expected):
                return
        raise SystemExit(f'Runtime symlink endpoint drift: {path}')
    finally:
        visited.remove(path)


def mapped_entry(path, entry):
    if entry is None:
        return None
    kind, data, mode = entry
    if kind != 'link':
        return {'kind': kind, 'data': data, 'mode': mode}
    link = os.fsdecode(data)
    resolved = posixpath.normpath(posixpath.join(posixpath.dirname(path), link))
    if resolved == '..' or resolved.startswith('../'):
        raise SystemExit(f'Escaping repository symlink: {path} -> {link}')
    target = map_path(resolved)
    mapped = map_path(path)
    adjusted = posixpath.relpath(target, posixpath.dirname(mapped))
    final = posixpath.normpath(posixpath.join(posixpath.dirname(mapped), adjusted))
    if final != target or target.startswith('/') or target.startswith('../'):
        raise SystemExit(f'Escaping runtime symlink: {path} -> {link}')
    return {'kind': 'link', 'data': os.fsencode(adjusted), 'mode': 0o777}


def runtime_dir(path, create=False):
    flags = os.O_RDONLY | getattr(os, 'O_DIRECTORY', 0) | getattr(os, 'O_NOFOLLOW', 0)
    fd = os.open('/', flags)
    try:
        for part in Path(path).parts[1:]:
            try:
                child = os.open(part, flags, dir_fd=fd)
            except FileNotFoundError:
                if not create:
                    raise
                os.mkdir(part, 0o755, dir_fd=fd)
                child = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = child
        return fd
    except BaseException:
        os.close(fd)
        raise


def parent_fd(rootfd, relative, create=False, created=None):
    pure = PurePosixPath(relative)
    if pure.is_absolute() or not pure.parts or any(part in ('', '.', '..') for part in pure.parts):
        raise SystemExit(f'Unsafe runtime path: {relative}')
    fd = os.dup(rootfd)
    traversed = []
    flags = os.O_RDONLY | getattr(os, 'O_DIRECTORY', 0) | getattr(os, 'O_NOFOLLOW', 0)
    try:
        for part in pure.parts[:-1]:
            try:
                child = os.open(part, flags, dir_fd=fd)
            except FileNotFoundError:
                if not create:
                    os.close(fd)
                    return None, pure.parts[-1]
                os.mkdir(part, 0o755, dir_fd=fd)
                traversed.append('/'.join((*traversed, part)))
                if created is not None:
                    created.append('/'.join((*traversed[:-1], part)))
                child = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = child
        return fd, pure.parts[-1]
    except BaseException:
        os.close(fd)
        raise


def read_live(rootfd, relative):
    fd, leaf = parent_fd(rootfd, relative)
    if fd is None:
        return None
    try:
        try:
            info = os.stat(leaf, dir_fd=fd, follow_symlinks=False)
        except FileNotFoundError:
            return None
        mode = stat.S_IMODE(info.st_mode)
        if stat.S_ISLNK(info.st_mode):
            return {'kind': 'link', 'data': os.fsencode(os.readlink(leaf, dir_fd=fd)),
                    'mode': mode, 'uid': info.st_uid, 'gid': info.st_gid,
                    'mtime_ns': info.st_mtime_ns}
        if not stat.S_ISREG(info.st_mode):
            raise SystemExit(f'Unexpected non-file runtime target: {relative}')
        filefd = os.open(leaf, os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0), dir_fd=fd)
        try:
            current = os.fstat(filefd)
            if (current.st_dev, current.st_ino) != (info.st_dev, info.st_ino):
                raise SystemExit(f'Runtime target changed while reading: {relative}')
            chunks = []
            while True:
                chunk = os.read(filefd, 1024 * 1024)
                if not chunk:
                    break
                chunks.append(chunk)
        finally:
            os.close(filefd)
        return {'kind': 'file', 'data': b''.join(chunks), 'mode': mode,
                'uid': info.st_uid, 'gid': info.st_gid, 'mtime_ns': info.st_mtime_ns}
    finally:
        os.close(fd)


def same_content(left, right, html=False):
    if left is None or right is None:
        return left is right
    if left['kind'] != right['kind']:
        return False
    if html and left['kind'] == 'file':
        return rendered_html_matches(left['data'], right['data'])
    return left['data'] == right['data']


def mode_allowed(actual, expected):
    if actual is None or expected is None or actual['kind'] != 'file' or expected['kind'] != 'file':
        return True
    return actual['mode'] & expected['mode'] == actual['mode']


def desired_state(after, before, actual):
    if after is None or after['kind'] != 'file' or before is None or before['kind'] != 'file' or actual is None:
        return after
    state = dict(after)
    restrictions = before['mode'] & ~actual['mode'] & 0o777
    state['mode'] &= ~restrictions
    return state


def rendered_html_matches(actual, expected):
    meta = re.compile(rb'(<meta name="miniapp-release" content=")([0-9a-f]{12})("[^>]*>)')
    actual_tags = list(meta.finditer(actual))
    expected_tags = list(meta.finditer(expected))
    if len(actual_tags) != 1 or len(expected_tags) != 1:
        return actual == expected
    live_token = actual_tags[0].group(2)
    expected_token = expected_tags[0].group(2)
    candidate = (expected[:expected_tags[0].start(2)] + live_token +
                 expected[expected_tags[0].end(2):])
    query = re.compile(rb'([?&]v=)' + re.escape(expected_token) + rb'(?=[&"\'\s]|$)')
    candidate = query.sub(lambda match: match.group(1) + live_token, candidate)
    inline = re.compile(rb'(\bvar\s+release\s*=\s*)(["\'])' +
                        re.escape(expected_token) + rb'\2')
    candidate = inline.sub(lambda match: match.group(1) + match.group(2) + live_token +
                           match.group(2), candidate)
    return actual == candidate


def add_record(records, path, before, after, strict, html=False, preserve_drift=False):
    old = records.get(path)
    record = {'before': before, 'after': after, 'strict': strict, 'html': html,
              'preserve_drift': preserve_drift}
    if old is not None and (old['before'] != before or old['after'] != after):
        raise SystemExit(f'Conflicting release sources for {path}')
    records[path] = record


def load_renderer():
    spec = importlib.util.spec_from_file_location('installed_miniapp_release', MINIAPP_HELPER)
    if not spec or not spec.loader:
        raise SystemExit(f'Installed Mini App renderer missing: {MINIAPP_HELPER}')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def rendered_map(revision, renderer):
    names = ('frontend/rent_map/index.html', 'deploy/miniapp-entry.html',
             'frontend/common/js/funcs.js', 'deploy/root-map-picker.js',
             'deploy/miniapp-cache-check.js')
    entries = {}
    for name in names:
        try:
            entries[name] = renderer.map_source(revision, name)
        except subprocess.CalledProcessError:
            continue
    required = ('frontend/rent_map/index.html', 'deploy/miniapp-entry.html',
                'frontend/common/js/funcs.js')
    if any(name not in entries for name in required):
        raise SystemExit(f'Cannot render Mini App at {revision}')
    content, helper_url = renderer.render(entries, revision)
    helper_path = 'js/' + helper_url.lstrip('/').removeprefix('js/')
    return content, entries, helper_path


def map_records(base, target, records, rootfd):
    renderer = load_renderer()
    old, old_entries, old_helper = rendered_map(base, renderer)
    new, new_entries, new_helper = rendered_map(target, renderer)
    for key, runtime_path in (
            ('frontend/rent_map/index.html', 'static/frontend/rent_map/index.html'),
            ('deploy/miniapp-entry.html', 'static/frontend/map_npm/dist/index.html')):
        add_record(records, runtime_path,
                   {'kind': 'file', 'data': old[key], 'mode': 0o644},
                   {'kind': 'file', 'data': new[key], 'mode': 0o644}, True, html=True)
    old_state = {'kind': 'file', 'data': old_entries['frontend/common/js/funcs.js'], 'mode': 0o644}
    new_state = {'kind': 'file', 'data': new_entries['frontend/common/js/funcs.js'], 'mode': 0o644}
    old_paths = [f'static/frontend/{area}/public/{old_helper}' for area in ('map_npm', 'graph_npm')]
    new_paths = [f'static/frontend/{area}/public/{new_helper}' for area in ('map_npm', 'graph_npm')]
    for path in old_paths:
        live = read_live(rootfd, path)
        if not same_content(live, old_state):
            raise SystemExit(f'Runtime helper drift: {path}')
    for path in new_paths:
        add_record(records, path, old_state if old_helper == new_helper else None, new_state, True)
    if old_state['data'] != new_state['data']:
        add_record(records, 'static/frontend/common/js/funcs.js', old_state, new_state, True)


def build_plan(base, target, rootfd):
    records = {}
    paths = changed_paths(base, target)
    base_tree = git_tree(base)
    target_tree = git_tree(target)
    for path in paths:
        if excluded(path):
            continue
        if ((base_tree.get(path) and base_tree[path][0] == 'link') or
                (target_tree.get(path) and target_tree[path][0] == 'link')):
            check_runtime_link(rootfd, path, base_tree, target_tree, base, target, set(paths))
        for tree in (base_tree, target_tree):
            if excluded(path):
                continue
            endpoint = validate_link(path, tree)
            if endpoint and endpoint[1]:
                alternate = target_tree if tree is base_tree else base_tree
                check_directory_alias(rootfd, endpoint[0], tree, alternate)
    map_changed = any(path.startswith('frontend/rent_map/') or path == 'frontend/common/js/funcs.js'
                      or path in MAP_EMBEDDED for path in paths)
    for path in paths:
        if excluded(path):
            continue
        if map_changed and (path in MAP_EMBEDDED or path == 'frontend/rent_map/index.html'):
            continue
        before = mapped_entry(path, git_entry(base, path))
        after = mapped_entry(path, git_entry(target, path))
        runtime_path = map_path(path)
        strict = path.startswith(('app/', 'telegram-bot/', 'frontend/'))
        filename = PurePosixPath(path).name
        preserve_drift = (
            path.startswith('app/') and filename == 'tests.py'
        ) or (
            path.startswith(('app/', 'telegram-bot/tests/')) and filename.startswith('test_') and path.endswith('.py')
        ) or (path.startswith('frontend/') and path.endswith(('.test.js', '.test.mjs')))
        add_record(records, runtime_path, before, after, strict, preserve_drift=preserve_drift)
    if map_changed:
        map_records(base, target, records, rootfd)
    return records


def state_matches(actual, expected, html=False):
    return same_content(actual, expected, html) and mode_allowed(actual, expected)


def plan_writes(rootfd, records):
    writes = []
    for path, record in sorted(records.items()):
        actual = read_live(rootfd, path)
        before, after, html = record['before'], record['after'], record['html']
        allowed = state_matches(actual, before, html) or state_matches(actual, after, html)
        first_install = not record['strict'] and actual is None
        if not allowed and not first_install:
            if record.get('preserve_drift'):
                print(f'Preserving drifted test module {path}; live file left unchanged')
                continue
            raise SystemExit(f'Runtime drift: {path}')
        desired = desired_state(after, before, actual)
        if after is None:
            if actual is not None:
                writes.append((path, record, actual))
        elif (actual is None or not same_content(actual, desired, html) or
              (actual['kind'] == 'file' and desired['kind'] == 'file' and
               actual['mode'] != desired['mode'])):
            record = dict(record, after=desired)
            writes.append((path, record, actual))
    return writes


def encode_state(state):
    if state is None:
        return None
    return {'kind': state['kind'], 'data': base64.b64encode(state['data']).decode(),
            'mode': state['mode'], 'uid': state['uid'], 'gid': state['gid'],
            'mtime_ns': state['mtime_ns']}


def save_checkpoint(writes):
    for part in (Path('/var'), Path('/var/backups')):
        info = part.lstat()
        if (not stat.S_ISDIR(info.st_mode) or info.st_uid != 0 or
                stat.S_IMODE(info.st_mode) & 0o022):
            raise SystemExit(f'Unsafe checkpoint parent: {part}')
    BACKUPS.mkdir(mode=0o755, exist_ok=True)
    info = BACKUPS.lstat()
    if (not stat.S_ISDIR(info.st_mode) or info.st_uid != 0 or
            stat.S_IMODE(info.st_mode) & 0o022):
        raise SystemExit(f'Unsafe checkpoint parent: {BACKUPS}')
    directory = Path(tempfile.mkdtemp(prefix='delta-', dir=BACKUPS))
    os.chown(directory, 0, 0)
    os.chmod(directory, 0o700)
    preimages = json.dumps({path: encode_state(actual) for path, _, actual in writes},
                           sort_keys=True, separators=(',', ':')).encode()
    checksums = f'{sha(preimages)}  preimages.json\n'.encode()
    for name, content in (('preimages.json', preimages), ('SHA256SUMS', checksums)):
        fd = os.open(directory / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_NOFOLLOW', 0), 0o600)
        try:
            os.fchown(fd, 0, 0)
            os.fchmod(fd, 0o600)
            _write_all(fd, content)
        finally:
            os.close(fd)
    if sha((directory / 'preimages.json').read_bytes()) != checksums.split()[0].decode():
        raise SystemExit(f'Checkpoint verification failed: {directory}')
    return directory


def _write_all(fd, data):
    offset = 0
    while offset < len(data):
        offset += os.write(fd, data[offset:])


def write_state(rootfd, relative, state, existing, app_uid, app_gid, created_dirs, restore=False):
    fd, leaf = parent_fd(rootfd, relative, create=state is not None, created=created_dirs)
    if fd is None:
        return
    temp = None
    try:
        try:
            os.stat(leaf, dir_fd=fd, follow_symlinks=False)
            exists = True
        except FileNotFoundError:
            exists = False
        if state is None:
            if exists:
                os.unlink(leaf, dir_fd=fd)
            return
        if restore:
            uid, gid = state['uid'], state['gid']
            mode = state['mode']
        else:
            uid = existing['uid'] if existing is not None else app_uid
            gid = existing['gid'] if existing is not None else app_gid
            mode = state['mode']
        temp = '.release-' + secrets.token_hex(12)
        if state['kind'] == 'link':
            os.symlink(os.fsdecode(state['data']), temp, dir_fd=fd)
            os.chown(temp, uid, gid, dir_fd=fd, follow_symlinks=False)
        else:
            filefd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_NOFOLLOW', 0),
                             0o600, dir_fd=fd)
            try:
                _write_all(filefd, state['data'])
                os.fchown(filefd, uid, gid)
                os.fchmod(filefd, mode)
                if state.get('mtime_ns') is not None:
                    os.utime(filefd, ns=(state['mtime_ns'], state['mtime_ns']))
            finally:
                os.close(filefd)
        os.replace(temp, leaf, src_dir_fd=fd, dst_dir_fd=fd)
        temp = None
    finally:
        if temp is not None:
            try:
                os.unlink(temp, dir_fd=fd)
            except FileNotFoundError:
                pass
        os.close(fd)


def remove_created_dirs(rootfd, paths):
    for path in reversed(paths):
        fd, leaf = parent_fd(rootfd, path)
        if fd is None:
            continue
        try:
            try:
                os.rmdir(leaf, dir_fd=fd)
            except OSError:
                pass
        finally:
            os.close(fd)


def release_migration_pending(app, migration):
    predecessor = RELEASE_MIGRATIONS[app, migration]
    applied = subprocess.check_output([
        '/usr/bin/sudo', '-n', '-u', 'postgres', '--', '/usr/bin/psql', '--no-psqlrc', '--no-password',
        '--set=ON_ERROR_STOP=1', '--tuples-only', '--no-align', '--dbname=blagodarie', '--command',
        f"SELECT name FROM django_migrations WHERE app = '{app}' AND name IN ('{predecessor}', '{migration}')",
    ], text=True).splitlines()
    if predecessor not in applied:
        raise RuntimeError(f'Required migration {app}.{predecessor} is missing.')
    return migration not in applied


def apply_release_migrations(checkpoint, migrations):
    app_dir = RUNTIME / 'source/app'
    commands = []
    for app, migration in migrations:
        command = [
            '/usr/bin/sudo', '-n', '-u', 'doverabot-app', '--', '/usr/bin/env',
            'DJANGO_SETTINGS_MODULE=app.settings', 'PYTHONDONTWRITEBYTECODE=1',
            APP_PYTHON, str(app_dir / 'manage.py'), 'migrate', app, migration, '--noinput', '--no-color',
        ]
        plan = subprocess.check_output([*command, '--plan'], cwd=app_dir, text=True)
        operations = [line for line in plan.splitlines() if line and not line[0].isspace()]
        if operations != ['Planned operations:', f'{app}.{migration}']:
            raise RuntimeError(f'Refusing unexpected migration plan for {app}.{migration}.')
        commands.append(command)

    dump = checkpoint / 'database.dump'
    fd = os.open(dump, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, 'wb') as output:
        subprocess.check_call([
            '/usr/bin/sudo', '-n', '-u', 'postgres', '--', '/usr/bin/pg_dump', '--no-password', '-Fc', 'blagodarie',
        ], stdout=output)
        os.fsync(output.fileno())
    subprocess.check_call(['/usr/bin/pg_restore', '--list', str(dump)], stdout=subprocess.DEVNULL)
    for (app, migration), command in zip(migrations, commands):
        subprocess.check_call(command, cwd=app_dir)
        if release_migration_pending(app, migration):
            raise RuntimeError(f'Migration {app}.{migration} was not recorded.')


def restart_services(writes, *, migrated_apps=()):
    services = []
    paths = [path for path, _, _ in writes]
    if migrated_apps or any(path.startswith('source/app/') for path in paths):
        services.append('blagodarie-gunicorn.service')
    if 'users' in migrated_apps or any(path.startswith('source/telegram-bot/') for path in paths):
        services.append('telegram-bot.service')
    if 'wote' in migrated_apps or any(
        path.startswith(('source/app/wote/', 'source/app/users/group_map_')) for path in paths
    ):
        services.append('blagodarie-group-map-websocket.service')
    if services:
        subprocess.check_call(['systemctl', 'restart', *services])
        subprocess.check_call(['systemctl', 'is-active', *services])
    return services


def deploy(writes, rootfd, app_uid, app_gid, backup, *, migrations=()):
    created_dirs = []
    applied = []
    migrated_apps = set()
    try:
        for path, record, preimage in writes:
            current = read_live(rootfd, path)
            if current != preimage:
                raise SystemExit(f'Runtime changed before write: {path}')
            write_state(rootfd, path, record['after'], preimage, app_uid, app_gid, created_dirs)
            applied.append((path, preimage))
        if migrations:
            apply_release_migrations(backup, migrations)
            migrated_apps = {app for app, _ in migrations}
        restart_services(writes, migrated_apps=migrated_apps)
    except BaseException:
        for path, old in reversed(applied):
            current = read_live(rootfd, path)
            write_state(rootfd, path, old, current, app_uid, app_gid, [], restore=True)
        remove_created_dirs(rootfd, created_dirs)
        try:
            restart_services(writes, migrated_apps=migrated_apps)
        except BaseException:
            pass
        raise
    print(f'project-deploy complete; {len(writes)} paths; checkpoint {backup}')


def main():
    if os.geteuid() != 0:
        raise SystemExit('Run through blagodarie-admin; root is required.')
    if len(sys.argv) != 4 or sys.argv[1] not in ('project-dry-run', 'project-deploy'):
        raise SystemExit('Expected project-dry-run|project-deploy BASE TARGET')
    action, base, target = sys.argv[1:]
    validate_revisions(base, target)
    rootfd = runtime_dir(RUNTIME)
    try:
        records = build_plan(base, target, rootfd)
        writes = plan_writes(rootfd, records)
        print(f'{action}: {base}..{target}; {len(records)} paths checked, {len(writes)} writes')
        for path, _, _ in writes:
            print(('delete ' if records[path]['after'] is None else 'write ') + path)
        migrations = []
        for label, migration in RELEASE_MIGRATIONS:
            record = records.get(f'source/app/{label}/migrations/{migration}.py')
            if not record or record['before'] is not None or record['after'] is None:
                continue
            pending = release_migration_pending(label, migration)
            print(f'migration {label}.{migration}: {"pending" if pending else "already applied"}')
            if pending:
                migrations.append((label, migration))
        if action == 'project-dry-run' or not (writes or migrations):
            return
        app = pwd.getpwnam('doverabot-app')
        backup = save_checkpoint(writes)
        deploy(writes, rootfd, app.pw_uid, app.pw_gid, backup, migrations=migrations)
    finally:
        os.close(rootfd)


if __name__ == '__main__':
    main()
