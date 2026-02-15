from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .paths import ensure_dirs, exports_dir, settings_path


@dataclass
class Settings:
    last_export_dir: str | None = None


def load_settings() -> Settings:
    ensure_dirs()
    p = settings_path()
    if not p.exists():
        return Settings()

    try:
        raw = json.loads(p.read_text(encoding='utf-8'))
        if isinstance(raw, dict):
            val = raw.get('last_export_dir')
            if isinstance(val, str) and val.strip():
                return Settings(last_export_dir=val)
    except Exception:
        pass

    return Settings()


def save_settings(s: Settings) -> None:
    ensure_dirs()
    p = settings_path()
    data: dict[str, Any] = {
        'last_export_dir': s.last_export_dir,
    }
    p.write_text(json.dumps(data, indent=2), encoding='utf-8')


def get_last_export_dir() -> Path:
    s = load_settings()
    if s.last_export_dir:
        try:
            p = Path(s.last_export_dir)
            if p.exists() and p.is_dir():
                return p
        except Exception:
            pass
    return exports_dir()


def set_last_export_dir(p: Path) -> None:
    s = load_settings()
    s.last_export_dir = str(p)
    save_settings(s)
