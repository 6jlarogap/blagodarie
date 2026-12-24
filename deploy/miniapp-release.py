"""Deploy the committed miniapp slice over the rescued archive."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

REPO = Path('/home/vdrzd/projects/blagodarie')
RUNTIME = Path('/opt/doverabot/releases/migration-20261109-k')
PYTHON = '/var/lib/doverabot-restore/dependencies.8xbdMYko/venvs/app/bin/python'
ARTIFACTS = Path('/tmp/scw-miniapp-artifacts')
NGINX = Path('/etc/nginx/sites-available/doverabot.ru')
PTH = Path(PYTHON).parent.parent / 'lib/python3.14/site-packages/doverabot_evening.pth'


def sha(data):
    return hashlib.sha256(data).hexdigest()


def run(*args, **kwargs):
    return subprocess.run(args, check=True, **kwargs)


def map_source(revision, name):
    return subprocess.check_output(['sudo', '-n', '-u', 'vdrzd', '--', 'git',
                                    '--no-replace-objects', '-C', str(REPO),
                                    'show', f'{revision}^{{commit}}:{name}'])


def render(entries, revision):
    helper = entries['frontend/common/js/funcs.js']
    helper_url = '/js/funcs.' + sha(helper)[:16] + '.js'
    rendered = dict(entries)
    for name in ('frontend/rent_map/index.html', 'deploy/miniapp-entry.html'):
        if b'__MINIAPP_CACHE_CHECK__' in entries[name]:
            check = entries['deploy/miniapp-cache-check.js']
            if b'</script' in check.lower():
                raise SystemExit('Miniapp cache check cannot be embedded in HTML')
            rendered[name] = entries[name].replace(b'/*__MINIAPP_CACHE_CHECK__*/', check)
    rendered['frontend/rent_map/index.html'] = rendered['frontend/rent_map/index.html'].replace(
        b'__ASSET_VERSION__', revision[:12].encode())
    landing = rendered['deploy/miniapp-entry.html']
    if b'__ROOT_MAP_PICKER__' in landing:
        picker = entries['deploy/root-map-picker.js']
        if b'</script' in picker.lower():
            raise SystemExit('Root map picker cannot be embedded in HTML')
        landing = landing.replace(b'/*__ROOT_MAP_PICKER__*/', picker)
    rendered['deploy/miniapp-entry.html'] = landing.replace(
        b'__FUNCS_ASSET__', helper_url.encode()).replace(b'__ASSET_VERSION__', revision[:12].encode())
    return rendered, helper_url


def file_hash(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def install(path, content, mode=0o644):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(content)
        if path.exists():
            state = path.stat()
            os.chown(temporary, state.st_uid, state.st_gid)
            os.chmod(temporary, state.st_mode & 0o777)
        else:
            os.chmod(temporary, mode)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def release_map(action, revision):
    directory = Path('frontend/rent_map')
    manifest = json.loads(map_source(revision, 'deploy/miniapp-release.json'))
    optional_assets = (
        directory / 'map-point-picker.js',
        directory / 'dating.js',
        directory / 'dating-game.js',
        directory / 'dating.css',
    )
    root_entry = Path('frontend/map_npm/dist/index.html')
    offer_entry = directory / 'index.html'
    contents = {path: map_source(revision, str(path))
                for path in (directory / 'code.js', directory / 'style.css', offer_entry)}
    if b'__ASSET_VERSION__' not in contents[offer_entry]:
        raise SystemExit('Missing map asset version placeholder')
    contents = {
        **{
            asset: map_source(revision, str(asset))
            for asset in optional_assets
            if str(asset) in manifest['sources']
        },
        **contents,
    }
    if directory / 'map-point-picker.js' in contents:
        entries = {name: map_source(revision, name) for name in (
            'deploy/miniapp-entry.html', 'deploy/root-map-picker.js', 'frontend/common/js/funcs.js')}
        if b'__MINIAPP_CACHE_CHECK__' in entries['deploy/miniapp-entry.html']:
            entries['deploy/miniapp-cache-check.js'] = map_source(revision, 'deploy/miniapp-cache-check.js')
        entries[str(offer_entry)] = contents[offer_entry]
        rendered, helper_url = render(entries, revision)
        helper_path = RUNTIME / 'static/frontend/map_npm/public' / helper_url.lstrip('/')
        if not helper_path.is_file() or file_hash(helper_path) != sha(entries['frontend/common/js/funcs.js']):
            raise SystemExit('Root landing helper requires a full release')
        contents[root_entry] = rendered['deploy/miniapp-entry.html']
        contents[offer_entry] = rendered[str(offer_entry)]
    contents[offer_entry] = contents[offer_entry].replace(b'__ASSET_VERSION__', revision[:12].encode())
    previous = {}
    updates = {}
    for source_path, content in contents.items():
        target = RUNTIME / 'static' / source_path
        if target.resolve() != target or not (target.is_file() or (source_path in optional_assets and not target.exists())):
            raise SystemExit(f'Unexpected target: {target}')
        current = target.read_bytes() if target.exists() else None
        if current == content:
            continue
        previous[target] = current
        updates[target] = content
    print(f'{action}: {len(updates)} map files to update; revision {revision}', flush=True)
    if action == 'miniapp-map-dry-run' or not updates:
        return
    backup = Path(tempfile.mkdtemp(prefix=f'doverabot-map-{revision[:12]}-', dir='/var/backups'))
    for target, content in previous.items():
        if content is None:
            continue
        saved = backup / target.relative_to(RUNTIME / 'static')
        saved.parent.mkdir(parents=True, exist_ok=True)
        saved.write_bytes(content)
        if file_hash(saved) != sha(content):
            raise SystemExit(f'Backup verification failed: {target}')
    (backup / 'new-files.json').write_text(json.dumps([str(path) for path in previous if previous[path] is None]))
    written = []
    try:
        for target, content in updates.items():
            install(target, content)
            written.append(target)
    except BaseException:
        print(f'Map deployment failed; restoring from {backup}', flush=True)
        for target in reversed(written):
            if previous[target] is None:
                target.unlink()
            else:
                install(target, previous[target])
        raise
    print(f'miniapp-map-deploy: installed {revision}; checkpoint {backup}')


def migrate_group_offers():
    app_dir = RUNTIME / 'source/app'
    command = [
        '/usr/bin/sudo', '-n', '-u', 'doverabot-app', '--', '/usr/bin/env',
        'DJANGO_SETTINGS_MODULE=app.settings', 'PYTHONDONTWRITEBYTECODE=1',
        PYTHON, str(app_dir / 'manage.py'),
    ]
    migrations = subprocess.check_output([*command, 'showmigrations', 'users', '--no-color'], cwd=app_dir, text=True)
    if '[X] 0073_group_offer_interest' not in {line.strip() for line in migrations.splitlines()}:
        run(*command, 'migrate', 'users', '0073_group_offer_interest', '--noinput', cwd=app_dir)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=['miniapp-dry-run', 'miniapp-deploy',
                                           'miniapp-map-dry-run', 'miniapp-map-deploy'])
    parser.add_argument('revision')
    args = parser.parse_args()
    revision = args.revision
    if len(revision) != 40 or any(c not in '0123456789abcdef' for c in revision):
        raise SystemExit('Expected a full commit revision')
    if args.action.startswith('miniapp-map-'):
        release_map(args.action, revision)
        return
    manifest = json.loads(map_source(revision, 'deploy/miniapp-release.json'))
    policy_path = (Path('/etc/blagodarie/miniapp-policy.json')
                   if Path(__file__).name == 'blagodarie-miniapp-release.py'
                   else Path(__file__).with_name('miniapp-release.json'))
    policy = json.loads(policy_path.read_bytes())
    if any(policy['sources'].get(name) != target or not isinstance(target, str)
           for name, target in manifest['sources'].items()):
        raise SystemExit('Unexpected deployment target')
    if manifest['wheels'] != policy['wheels']:
        raise SystemExit('Unexpected dependency wheels')
    entries = {name: map_source(revision, name) for name in manifest['sources']}
    if b'__ROOT_MAP_PICKER__' in entries['deploy/miniapp-entry.html']:
        entries['deploy/root-map-picker.js'] = map_source(revision, 'deploy/root-map-picker.js')
    if b'__MINIAPP_CACHE_CHECK__' in entries['deploy/miniapp-entry.html']:
        entries['deploy/miniapp-cache-check.js'] = map_source(revision, 'deploy/miniapp-cache-check.js')
    entries, helper_url = render(entries, revision)
    payload = {RUNTIME / target: entries[name] for name, target in manifest['sources'].items()}
    for target in ('frontend/map_npm/public', 'frontend/graph_npm/public'):
        payload[RUNTIME / 'static' / target / helper_url.lstrip('/')] = entries['frontend/common/js/funcs.js']
    for name, info in manifest['artifacts'].items():
        if not re.fullmatch(r'(main|sphere)/(index\.html|assets/[A-Za-z0-9_-]+\.(js|css))', name):
            raise SystemExit(f'Unexpected artifact: {name}')
        variant, relative = name.split('/', 1)
        directory = 'graph_npm/miniapp' if variant == 'main' else 'rent_map/group-sphere'
        if info['target'] != f'static/frontend/{directory}/{relative}':
            raise SystemExit(f'Unexpected artifact target: {name}')
        content = subprocess.check_output(['sudo', '-n', '-u', 'vdrzd', '--', 'cat', str(ARTIFACTS / name)])
        if sha(content) != info['sha256']:
            raise SystemExit(f'Artifact checksum failed: {name}')
        payload[RUNTIME / info['target']] = content
    payload[NGINX] = map_source(revision, 'deploy/nginx/miniapp-live.conf')
    nginx_policy = (Path('/etc/blagodarie/miniapp-nginx.conf')
                    if Path(__file__).name == 'blagodarie-miniapp-release.py'
                    else Path(__file__).with_name('miniapp-live.conf'))
    if payload[NGINX] != nginx_policy.read_bytes():
        raise SystemExit('Unexpected nginx configuration')
    dependency = Path('/opt/doverabot/dependencies') / ('evening-' + revision[:12])
    payload[PTH] = (str(dependency) + '\n').encode()
    wheels = {}
    for name, expected in policy['wheels'].items():
        wheels[name] = (ARTIFACTS / 'wheels' / name).read_bytes()
        if sha(wheels[name]) != expected:
            raise SystemExit(f'Wheel checksum failed: {name}')
    for path in payload:
        if path.resolve() != path or (path.exists() and not path.is_file()):
            raise SystemExit(f'Unexpected target: {path}')
    if args.action == 'miniapp-dry-run':
        print(f'miniapp-dry-run: {len(payload)} files, validated artifacts/wheels; revision {revision}')
        return
    backup = Path(tempfile.mkdtemp(prefix=f'doverabot-miniapp-{revision[:12]}-', dir='/var/backups'))
    # The additive table remains on rollback; restoring code must not erase choices.
    with (backup / 'database.dump').open('wb') as stream:
        run('sudo', '-n', '-u', 'postgres', 'pg_dump', '-Fc', 'blagodarie', stdout=stream)
    run('pg_restore', '--list', str(backup / 'database.dump'), stdout=subprocess.DEVNULL)
    existing = [str(path).lstrip('/') for path in payload if path.exists()]
    run('tar', '-C', '/', '-cpf', str(backup / 'code.tar'), *existing)
    (backup / 'new-files.json').write_text(json.dumps([str(p) for p in payload if not p.exists()]))
    checks = '\n'.join(f'{file_hash(backup / name)}  {name}'
                       for name in ('database.dump', 'code.tar')) + '\n'
    (backup / 'SHA256SUMS').write_text(checks)
    run('sha256sum', '--check', '--status', 'SHA256SUMS', cwd=backup)
    if not dependency.exists():
        dependency.parent.mkdir(parents=True, exist_ok=True)
        temporary = Path(tempfile.mkdtemp(prefix='.evening-', dir=dependency.parent))
        try:
            with tempfile.TemporaryDirectory() as wheel_dir:
                for name, data in wheels.items():
                    (Path(wheel_dir) / name).write_bytes(data)
                run(PYTHON, '-I', '-m', 'pip', 'install', '--no-index', '--find-links', wheel_dir,
                    '--target', str(temporary), 'timezonefinder==9.2.0', stdout=subprocess.DEVNULL)
            temporary.chmod(0o755)
            temporary.rename(dependency)
        finally:
            if temporary.exists():
                shutil.rmtree(temporary)
    try:
        for path, content in payload.items():
            if path != NGINX:
                install(path, content)
        run(PYTHON, '-I', '-c', 'from timezonefinder import TimezoneFinder; '
            'assert TimezoneFinder().timezone_at(lat=15.6,lng=73.7)=="Asia/Kolkata"')
        migrate_group_offers()
        install(NGINX, payload[NGINX])
        run('nginx', '-t')
        run('systemctl', 'restart', 'blagodarie-gunicorn.service', 'telegram-bot.service')
        run('systemctl', 'reload', 'nginx')
        run('systemctl', 'is-active', 'blagodarie-gunicorn.service', 'telegram-bot.service', 'nginx')
    except BaseException:
        run('tar', '-C', '/', '-xpf', str(backup / 'code.tar'))
        for name in json.loads((backup / 'new-files.json').read_text()):
            Path(name).unlink(missing_ok=True)
        run('nginx', '-t')
        run('systemctl', 'restart', 'blagodarie-gunicorn.service', 'telegram-bot.service')
        run('systemctl', 'reload', 'nginx')
        raise
    print(f'miniapp-deploy: {len(payload)} files; revision {revision}; checkpoint {backup}')


if __name__ == '__main__':
    main()
