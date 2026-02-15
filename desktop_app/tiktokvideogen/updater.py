from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from . import paths


@dataclass
class ReleaseInfo:
    version: str
    asset_name: str
    asset_url: str


def _parse_version(tag: str) -> str:
    t = (tag or '').strip()
    if t.lower().startswith('v'):
        t = t[1:]
    return t


def _version_tuple(v: str) -> tuple[int, int, int]:
    parts = (v or '').strip().split('.')
    nums: list[int] = []
    for p in parts[:3]:
        try:
            nums.append(int(re.sub(r'[^0-9].*$', '', p)))
        except Exception:
            nums.append(0)
    while len(nums) < 3:
        nums.append(0)
    return nums[0], nums[1], nums[2]


def is_newer(latest: str, current: str) -> bool:
    return _version_tuple(latest) > _version_tuple(current)


def fetch_latest_manifest(manifest_url: str) -> ReleaseInfo:
    url = (manifest_url or '').strip()
    if not url:
        raise RuntimeError('Update manifest URL is not configured.')

    req = urllib.request.Request(
        url,
        headers={
            'Accept': 'application/json',
            'User-Agent': 'TikTokVideoGen-Updater',
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            raw = r.read().decode('utf-8', errors='ignore')
    except urllib.error.HTTPError as e:
        raise RuntimeError(f'Update manifest request failed (HTTP {e.code}): {url}') from e
    except urllib.error.URLError as e:
        raise RuntimeError(f'Could not reach update manifest URL: {url}') from e

    data = json.loads(raw)
    if not isinstance(data, dict):
        raise RuntimeError('Invalid update manifest: expected JSON object.')

    version = _parse_version(str(data.get('version') or ''))
    asset_url = str(data.get('url') or '').strip()
    asset_name = str(data.get('asset_name') or '').strip()

    if not version:
        raise RuntimeError('Invalid update manifest: missing version.')
    if not asset_url:
        raise RuntimeError('Invalid update manifest: missing url.')
    if not asset_name:
        asset_name = f'TikTokVideoGenSetup-{version}.exe'

    return ReleaseInfo(version=version, asset_name=asset_name, asset_url=asset_url)


def fetch_latest_release(repo: str) -> ReleaseInfo:
    owner_repo = (repo or '').strip().rstrip('/')
    if owner_repo.lower().endswith('.git'):
        owner_repo = owner_repo[:-4]
    if owner_repo.lower().startswith('https://github.com/'):
        owner_repo = owner_repo[len('https://github.com/') :]
    owner_repo = owner_repo.strip('/')

    api = f'https://api.github.com/repos/{owner_repo}/releases/latest'
    req = urllib.request.Request(
        api,
        headers={
            'Accept': 'application/vnd.github+json',
            'User-Agent': 'TikTokVideoGen-Updater',
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            raw = r.read().decode('utf-8', errors='ignore')
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise RuntimeError(
                f'GitHub update source not found for "{owner_repo}" (HTTP 404). '
                'Ensure the repo is public and has a published Release, or set UPDATE_MANIFEST_URL.'
            ) from e
        raise RuntimeError(f'GitHub update check failed (HTTP {e.code}) for "{owner_repo}".') from e
    except urllib.error.URLError as e:
        raise RuntimeError('Could not reach GitHub to check updates.') from e

    data = json.loads(raw)
    tag = data.get('tag_name') or data.get('name') or ''
    version = _parse_version(str(tag))

    assets = data.get('assets') or []
    if not isinstance(assets, list):
        assets = []

    chosen = None
    for a in assets:
        if not isinstance(a, dict):
            continue
        name = str(a.get('name') or '')
        url = str(a.get('browser_download_url') or '')
        if not name.lower().endswith('.exe'):
            continue
        if 'tiktokvideogensetup' not in name.lower():
            continue
        if not url:
            continue
        chosen = (name, url)
        if version and version in name:
            break

    if not chosen:
        raise RuntimeError('No installer .exe asset found in latest GitHub release.')

    asset_name, asset_url = chosen
    return ReleaseInfo(version=version or '0.0.0', asset_name=asset_name, asset_url=asset_url)


def download_installer(
    url: str,
    *,
    dest_dir: Path | None = None,
    progress_cb: Callable[[int, int | None], None] | None = None,
) -> Path:
    paths.ensure_dirs()
    if dest_dir is None:
        dest_dir = paths.app_data_dir() / 'updates'
    dest_dir.mkdir(parents=True, exist_ok=True)

    ts = int(time.time())
    dl_url = url
    if '?' in dl_url:
        dl_url = f'{dl_url}&t={ts}'
    else:
        dl_url = f'{dl_url}?t={ts}'

    filename = f'TikTokVideoGenSetup-{ts}.exe'
    dest = dest_dir / filename
    temp_dest = dest.with_suffix('.download')

    req = urllib.request.Request(
        dl_url,
        headers={
            'User-Agent': 'TikTokVideoGen-Updater',
        },
    )
    with urllib.request.urlopen(req, timeout=30) as r:
        total: int | None = None
        cl = r.headers.get('Content-Length')
        if cl:
            try:
                parsed = int(cl)
                if parsed > 0:
                    total = parsed
            except Exception:
                total = None

        received = 0
        with temp_dest.open('wb') as f:
            while True:
                chunk = r.read(1024 * 256)
                if not chunk:
                    break
                f.write(chunk)
                received += len(chunk)
                if progress_cb is not None:
                    progress_cb(received, total)

    if temp_dest.stat().st_size <= 0:
        try:
            temp_dest.unlink(missing_ok=True)
        except Exception:
            pass
        raise RuntimeError('Installer download failed: received empty file.')

    if progress_cb is not None:
        progress_cb(temp_dest.stat().st_size, temp_dest.stat().st_size)

    temp_dest.replace(dest)
    return dest


def run_installer(installer_path: Path) -> None:
    import os
    import subprocess

    p = Path(installer_path)
    if not p.exists():
        raise FileNotFoundError(str(p))

    log_path = paths.app_data_dir() / 'logs' / f'installer_{int(time.time())}.log'
    log_path.parent.mkdir(parents=True, exist_ok=True)

    cmd = [
        str(p),
        '/SP-',
        '/VERYSILENT',
        '/SUPPRESSMSGBOXES',
        '/CLOSEAPPLICATIONS',
        '/FORCECLOSEAPPLICATIONS',
        '/RESTARTAPPLICATIONS',
        '/NORESTART',
        f'/LOG={str(log_path)}',
    ]

    kwargs = {
        'cwd': str(p.parent),
    }
    if os.name == 'nt':
        kwargs['creationflags'] = getattr(subprocess, 'CREATE_NO_WINDOW', 0)

    subprocess.Popen(cmd, **kwargs)
