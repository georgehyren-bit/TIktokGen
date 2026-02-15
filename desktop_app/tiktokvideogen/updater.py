from __future__ import annotations

import json
import re
import time
import urllib.request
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
    with urllib.request.urlopen(req, timeout=20) as r:
        raw = r.read().decode('utf-8', errors='ignore')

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


def download_installer(url: str, *, dest_dir: Path | None = None) -> Path:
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

    req = urllib.request.Request(
        dl_url,
        headers={
            'User-Agent': 'TikTokVideoGen-Updater',
        },
    )
    with urllib.request.urlopen(req, timeout=120) as r:
        data = r.read()

    dest.write_bytes(data)
    return dest


def run_installer(installer_path: Path) -> None:
    import os
    import subprocess

    p = Path(installer_path)
    if not p.exists():
        raise FileNotFoundError(str(p))

    cmd = [
        str(p),
        '/VERYSILENT',
        '/SUPPRESSMSGBOXES',
        '/NORESTART',
    ]

    kwargs = {
        'cwd': str(p.parent),
    }
    if os.name == 'nt':
        kwargs['creationflags'] = getattr(subprocess, 'CREATE_NO_WINDOW', 0)

    subprocess.Popen(cmd, **kwargs)
