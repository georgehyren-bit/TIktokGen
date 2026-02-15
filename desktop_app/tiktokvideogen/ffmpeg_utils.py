from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from shutil import which


def is_frozen() -> bool:
    return bool(getattr(sys, 'frozen', False))


def resource_dir() -> Path:
    # When frozen with PyInstaller, files added via --add-data live under _MEIPASS.
    if is_frozen() and hasattr(sys, '_MEIPASS'):
        return Path(getattr(sys, '_MEIPASS'))
    return Path(__file__).resolve().parents[2]


def bundled_ffmpeg_dir() -> Path:
    # repo_root/vendor/ffmpeg/bin
    return resource_dir() / 'vendor' / 'ffmpeg' / 'bin'


def _works(exe: Path) -> bool:
    try:
        if not exe.exists():
            return False
        kwargs: dict[str, object] = {
            'capture_output': True,
            'text': True,
            'encoding': 'utf-8',
            'errors': 'replace',
        }
        if os.name == 'nt':
            kwargs['creationflags'] = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
        p = subprocess.run([str(exe), '-hide_banner', '-version'], **kwargs)
        return p.returncode == 0
    except Exception:
        return False


def find_ffmpeg() -> Path:
    candidates: list[Path] = []

    # 1) bundled
    b = bundled_ffmpeg_dir() / 'ffmpeg.exe'
    candidates.append(b)

    # 2) PATH
    p = which('ffmpeg')
    if p:
        candidates.append(Path(p))

    for c in candidates:
        if _works(c):
            return c

    raise FileNotFoundError(
        'ffmpeg.exe not found. Expected at vendor/ffmpeg/bin/ffmpeg.exe or on PATH. '
        'Run desktop_app/scripts/extract_ffmpeg.py to populate vendor/ffmpeg.'
    )


def find_ffprobe() -> Path | None:
    b = bundled_ffmpeg_dir() / 'ffprobe.exe'
    if _works(b):
        return b

    p = which('ffprobe')
    if p:
        pp = Path(p)
        if _works(pp):
            return pp

    return None
