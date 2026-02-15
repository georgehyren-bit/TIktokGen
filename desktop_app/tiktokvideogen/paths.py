from __future__ import annotations

import os
from pathlib import Path

from platformdirs import user_data_dir

APP_NAME = 'TikTokVideoGen'


def app_data_dir() -> Path:
    base = user_data_dir(APP_NAME, appauthor=False)
    return Path(base)


def ensure_dirs() -> None:
    db_path().parent.mkdir(parents=True, exist_ok=True)
    assets_dir().mkdir(parents=True, exist_ok=True)
    music_dir().mkdir(parents=True, exist_ok=True)
    intros_dir().mkdir(parents=True, exist_ok=True)
    images_dir().mkdir(parents=True, exist_ok=True)
    generated_dir().mkdir(parents=True, exist_ok=True)
    exports_dir().mkdir(parents=True, exist_ok=True)


def db_path() -> Path:
    return app_data_dir() / 'db.sqlite'


def settings_path() -> Path:
    return app_data_dir() / 'settings.json'


def assets_dir() -> Path:
    return app_data_dir() / 'assets'


def music_dir() -> Path:
    return assets_dir() / 'music'


def intros_dir() -> Path:
    return assets_dir() / 'intros'


def images_dir() -> Path:
    return assets_dir() / 'images'


def generated_dir() -> Path:
    return app_data_dir() / 'generated'


def exports_dir() -> Path:
    return app_data_dir() / 'exports'


def can_write_appdata() -> bool:
    try:
        ensure_dirs()
        test = app_data_dir() / '.__write_test'
        test.write_text('ok', encoding='utf-8')
        test.unlink(missing_ok=True)
        return True
    except Exception:
        return False


def env_debug() -> dict[str, str]:
    return {
        'LOCALAPPDATA': os.getenv('LOCALAPPDATA', ''),
        'APPDATA': os.getenv('APPDATA', ''),
        'USERPROFILE': os.getenv('USERPROFILE', ''),
    }
