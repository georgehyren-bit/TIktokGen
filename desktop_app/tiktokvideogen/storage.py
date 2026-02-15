from __future__ import annotations

import shutil
from pathlib import Path
from uuid import uuid4

from . import paths


def _safe_suffix(p: Path) -> str:
    suf = p.suffix
    if not suf:
        return ''
    if len(suf) > 10:
        return suf[:10]
    return suf


def import_asset(src_path: str | Path, *, kind: str) -> Path:
    """Copy a user-selected file into the app-managed asset folder.

    kind: one of 'music', 'intros', 'images'
    """

    paths.ensure_dirs()
    src = Path(src_path)
    if not src.exists() or not src.is_file():
        raise FileNotFoundError(f'File not found: {src}')

    if kind == 'music':
        dest_dir = paths.music_dir()
    elif kind == 'intros':
        dest_dir = paths.intros_dir()
    elif kind == 'images':
        dest_dir = paths.images_dir()
    else:
        raise ValueError(f'Unknown asset kind: {kind}')

    dest_dir.mkdir(parents=True, exist_ok=True)

    suffix = _safe_suffix(src)
    dest = dest_dir / f'{uuid4()}{suffix}'
    shutil.copyfile(str(src), str(dest))
    return dest


def delete_file(p: str | Path) -> None:
    try:
        Path(p).unlink(missing_ok=True)
    except Exception:
        pass
