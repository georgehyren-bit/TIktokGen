from __future__ import annotations

import random
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable
from uuid import uuid4

from .paths import db_path, ensure_dirs


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def connect() -> sqlite3.Connection:
    ensure_dirs()
    con = sqlite3.connect(db_path())
    con.row_factory = sqlite3.Row
    return con


def init_db() -> None:
    ensure_dirs()
    con = connect()
    try:
        con.execute(
            """
            CREATE TABLE IF NOT EXISTS music_assets (
              id TEXT PRIMARY KEY,
              filename TEXT NOT NULL,
              stored_path TEXT NOT NULL,
              beat_drop_time REAL,
              created_at TEXT NOT NULL
            )
            """
        )
        con.execute(
            """
            CREATE TABLE IF NOT EXISTS intro_assets (
              id TEXT PRIMARY KEY,
              filename TEXT NOT NULL,
              stored_path TEXT NOT NULL,
              hook_zone_top REAL,
              hook_zone_bottom REAL,
              edition_zone_top REAL,
              edition_zone_bottom REAL,
              created_at TEXT NOT NULL
            )
            """
        )
        intro_cols = {r['name'] for r in con.execute("PRAGMA table_info(intro_assets)").fetchall()}
        if 'hook_zone_top' not in intro_cols:
            con.execute("ALTER TABLE intro_assets ADD COLUMN hook_zone_top REAL")
        if 'hook_zone_bottom' not in intro_cols:
            con.execute("ALTER TABLE intro_assets ADD COLUMN hook_zone_bottom REAL")
        if 'edition_zone_top' not in intro_cols:
            con.execute("ALTER TABLE intro_assets ADD COLUMN edition_zone_top REAL")
        if 'edition_zone_bottom' not in intro_cols:
            con.execute("ALTER TABLE intro_assets ADD COLUMN edition_zone_bottom REAL")
        con.execute(
            """
            CREATE TABLE IF NOT EXISTS image_assets (
              id TEXT PRIMARY KEY,
              filename TEXT NOT NULL,
              stored_path TEXT NOT NULL,
              tags TEXT,
              created_at TEXT NOT NULL
            )
            """
        )
        con.execute(
            """
            CREATE TABLE IF NOT EXISTS batch_hooks (
              id TEXT PRIMARY KEY,
              title TEXT NOT NULL,
              hook_x REAL,
              hook_y REAL,
              hook_size INTEGER,
              hook_drop_down INTEGER,
              created_at TEXT NOT NULL
            )
            """
        )
        cols = {r['name'] for r in con.execute("PRAGMA table_info(batch_hooks)").fetchall()}
        if 'hook_x' not in cols:
            con.execute("ALTER TABLE batch_hooks ADD COLUMN hook_x REAL")
        if 'hook_y' not in cols:
            con.execute("ALTER TABLE batch_hooks ADD COLUMN hook_y REAL")
        if 'hook_size' not in cols:
            con.execute("ALTER TABLE batch_hooks ADD COLUMN hook_size INTEGER")
        if 'hook_drop_down' not in cols:
            con.execute("ALTER TABLE batch_hooks ADD COLUMN hook_drop_down INTEGER")
        con.execute(
            """
            CREATE TABLE IF NOT EXISTS batch_editions (
              id TEXT PRIMARY KEY,
              title TEXT NOT NULL,
              edition_x REAL,
              edition_y REAL,
              edition_size INTEGER,
              edition_drop_down INTEGER,
              created_at TEXT NOT NULL
            )
            """
        )
        edition_cols = {r['name'] for r in con.execute("PRAGMA table_info(batch_editions)").fetchall()}
        if 'edition_x' not in edition_cols:
            con.execute("ALTER TABLE batch_editions ADD COLUMN edition_x REAL")
        if 'edition_y' not in edition_cols:
            con.execute("ALTER TABLE batch_editions ADD COLUMN edition_y REAL")
        if 'edition_size' not in edition_cols:
            con.execute("ALTER TABLE batch_editions ADD COLUMN edition_size INTEGER")
        if 'edition_drop_down' not in edition_cols:
            con.execute("ALTER TABLE batch_editions ADD COLUMN edition_drop_down INTEGER")
        con.commit()
    finally:
        con.close()


def add_batch_edition(
    *,
    title: str,
    edition_x: float | None = None,
    edition_y: float | None = None,
    edition_size: int | None = None,
    edition_drop_down: int | None = None,
) -> str:
    init_db()
    text = (title or '').strip()
    if not text:
        raise ValueError('Edition title cannot be empty.')
    eid = str(uuid4())
    con = connect()
    try:
        con.execute(
            "INSERT INTO batch_editions (id, title, edition_x, edition_y, edition_size, edition_drop_down, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (eid, text, edition_x, edition_y, edition_size, edition_drop_down, _utc_now_iso()),
        )
        con.commit()
        return eid
    finally:
        con.close()


def update_batch_edition(
    edition_id: str,
    *,
    title: str,
    edition_size: int | None,
    edition_drop_down: int | None,
) -> None:
    init_db()
    text = (title or '').strip()
    if not text:
        raise ValueError('Edition title cannot be empty.')
    con = connect()
    try:
        con.execute(
            "UPDATE batch_editions SET title = ?, edition_size = ?, edition_drop_down = ? WHERE id = ?",
            (text, edition_size, edition_drop_down, edition_id),
        )
        con.commit()
    finally:
        con.close()


def list_batch_editions() -> list[BatchEdition]:
    init_db()
    con = connect()
    try:
        rows = con.execute(
            "SELECT id, title, edition_x, edition_y, edition_size, edition_drop_down FROM batch_editions ORDER BY created_at DESC"
        ).fetchall()
        return [
            BatchEdition(
                id=r['id'],
                title=r['title'],
                edition_x=r['edition_x'],
                edition_y=r['edition_y'],
                edition_size=r['edition_size'],
                edition_drop_down=r['edition_drop_down'],
            )
            for r in rows
        ]
    finally:
        con.close()


def update_batch_hook(
    hook_id: str,
    *,
    title: str,
    hook_size: int | None,
    hook_drop_down: int | None,
) -> None:
    init_db()
    text = (title or '').strip()
    if not text:
        raise ValueError('Hook title cannot be empty.')
    con = connect()
    try:
        con.execute(
            "UPDATE batch_hooks SET title = ?, hook_size = ?, hook_drop_down = ? WHERE id = ?",
            (text, hook_size, hook_drop_down, hook_id),
        )
        con.commit()
    finally:
        con.close()


def list_batch_hooks() -> list[BatchHook]:
    init_db()
    con = connect()
    try:
        rows = con.execute(
            "SELECT id, title, hook_x, hook_y, hook_size, hook_drop_down FROM batch_hooks ORDER BY created_at DESC"
        ).fetchall()
        return [
            BatchHook(
                id=r['id'],
                title=r['title'],
                hook_x=r['hook_x'],
                hook_y=r['hook_y'],
                hook_size=r['hook_size'],
                hook_drop_down=r['hook_drop_down'],
            )
            for r in rows
        ]
    finally:
        con.close()


def add_batch_hook(
    *,
    title: str,
    hook_x: float | None = None,
    hook_y: float | None = None,
    hook_size: int | None = None,
    hook_drop_down: int | None = None,
) -> str:
    init_db()
    text = (title or '').strip()
    if not text:
        raise ValueError('Hook title cannot be empty.')
    hid = str(uuid4())
    con = connect()
    try:
        con.execute(
            "INSERT INTO batch_hooks (id, title, hook_x, hook_y, hook_size, hook_drop_down, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (hid, text, hook_x, hook_y, hook_size, hook_drop_down, _utc_now_iso()),
        )
        con.commit()
        return hid
    finally:
        con.close()


@dataclass
class MusicAsset:
    id: str
    filename: str
    stored_path: str
    beat_drop_time: float | None


@dataclass
class IntroAsset:
    id: str
    filename: str
    stored_path: str
    hook_zone_top: float | None = None
    hook_zone_bottom: float | None = None
    edition_zone_top: float | None = None
    edition_zone_bottom: float | None = None


@dataclass
class ImageAsset:
    id: str
    filename: str
    stored_path: str
    tags: str | None


@dataclass
class BatchHook:
    id: str
    title: str
    hook_x: float | None = None
    hook_y: float | None = None
    hook_size: int | None = None
    hook_drop_down: int | None = None


@dataclass
class BatchEdition:
    id: str
    title: str
    edition_x: float | None = None
    edition_y: float | None = None
    edition_size: int | None = None
    edition_drop_down: int | None = None


def add_music(*, filename: str, stored_path: str, beat_drop_time: float | None) -> str:
    init_db()
    mid = str(uuid4())
    con = connect()
    try:
        con.execute(
            "INSERT INTO music_assets (id, filename, stored_path, beat_drop_time, created_at) VALUES (?, ?, ?, ?, ?)",
            (mid, filename, stored_path, beat_drop_time, _utc_now_iso()),
        )
        con.commit()
        return mid
    finally:
        con.close()


def add_intro(*, filename: str, stored_path: str) -> str:
    init_db()
    iid = str(uuid4())
    con = connect()
    try:
        con.execute(
            "INSERT INTO intro_assets (id, filename, stored_path, hook_zone_top, hook_zone_bottom, edition_zone_top, edition_zone_bottom, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (iid, filename, stored_path, None, None, None, None, _utc_now_iso()),
        )
        con.commit()
        return iid
    finally:
        con.close()


def add_image(*, filename: str, stored_path: str, tags: str | None) -> str:
    init_db()
    iid = str(uuid4())
    con = connect()
    try:
        con.execute(
            "INSERT INTO image_assets (id, filename, stored_path, tags, created_at) VALUES (?, ?, ?, ?, ?)",
            (iid, filename, stored_path, tags, _utc_now_iso()),
        )
        con.commit()
        return iid
    finally:
        con.close()


def list_music() -> list[MusicAsset]:
    init_db()
    con = connect()
    try:
        rows = con.execute(
            "SELECT id, filename, stored_path, beat_drop_time FROM music_assets ORDER BY created_at DESC"
        ).fetchall()
        return [
            MusicAsset(
                id=r['id'],
                filename=r['filename'],
                stored_path=r['stored_path'],
                beat_drop_time=r['beat_drop_time'],
            )
            for r in rows
        ]
    finally:
        con.close()


def list_intros() -> list[IntroAsset]:
    init_db()
    con = connect()
    try:
        rows = con.execute(
            "SELECT id, filename, stored_path, hook_zone_top, hook_zone_bottom, edition_zone_top, edition_zone_bottom FROM intro_assets ORDER BY created_at DESC"
        ).fetchall()
        return [
            IntroAsset(
                id=r['id'],
                filename=r['filename'],
                stored_path=r['stored_path'],
                hook_zone_top=r['hook_zone_top'],
                hook_zone_bottom=r['hook_zone_bottom'],
                edition_zone_top=r['edition_zone_top'],
                edition_zone_bottom=r['edition_zone_bottom'],
            )
            for r in rows
        ]
    finally:
        con.close()


def list_images() -> list[ImageAsset]:
    init_db()
    con = connect()
    try:
        rows = con.execute(
            "SELECT id, filename, stored_path, tags FROM image_assets ORDER BY created_at DESC"
        ).fetchall()
        return [
            ImageAsset(id=r['id'], filename=r['filename'], stored_path=r['stored_path'], tags=r['tags']) for r in rows
        ]
    finally:
        con.close()


def delete_music(asset_id: str) -> None:
    init_db()
    con = connect()
    try:
        con.execute("DELETE FROM music_assets WHERE id = ?", (asset_id,))
        con.commit()
    finally:
        con.close()


def update_music_beat_drop(asset_id: str, beat_drop_time: float | None) -> None:
    init_db()
    con = connect()
    try:
        con.execute(
            "UPDATE music_assets SET beat_drop_time = ? WHERE id = ?",
            (beat_drop_time, asset_id),
        )
        con.commit()
    finally:
        con.close()


def delete_intro(asset_id: str) -> None:
    init_db()
    con = connect()
    try:
        con.execute("DELETE FROM intro_assets WHERE id = ?", (asset_id,))
        con.commit()
    finally:
        con.close()


def delete_image(asset_id: str) -> None:
    init_db()
    con = connect()
    try:
        con.execute("DELETE FROM image_assets WHERE id = ?", (asset_id,))
        con.commit()
    finally:
        con.close()


def delete_batch_hook(hook_id: str) -> None:
    init_db()
    con = connect()
    try:
        con.execute("DELETE FROM batch_hooks WHERE id = ?", (hook_id,))
        con.commit()
    finally:
        con.close()


def delete_batch_edition(edition_id: str) -> None:
    init_db()
    con = connect()
    try:
        con.execute("DELETE FROM batch_editions WHERE id = ?", (edition_id,))
        con.commit()
    finally:
        con.close()


def update_batch_hook_layout(
    hook_id: str,
    *,
    hook_x: float | None,
    hook_y: float | None,
    hook_size: int | None,
    hook_drop_down: int | None = None,
) -> None:
    init_db()
    con = connect()
    try:
        con.execute(
            "UPDATE batch_hooks SET hook_x = ?, hook_y = ?, hook_size = ?, hook_drop_down = ? WHERE id = ?",
            (hook_x, hook_y, hook_size, hook_drop_down, hook_id),
        )
        con.commit()
    finally:
        con.close()


def update_intro_safe_zones(
    intro_id: str,
    *,
    hook_zone_top: float | None,
    hook_zone_bottom: float | None,
    edition_zone_top: float | None,
    edition_zone_bottom: float | None,
) -> None:
    init_db()
    con = connect()
    try:
        con.execute(
            "UPDATE intro_assets SET hook_zone_top = ?, hook_zone_bottom = ?, edition_zone_top = ?, edition_zone_bottom = ? WHERE id = ?",
            (hook_zone_top, hook_zone_bottom, edition_zone_top, edition_zone_bottom, intro_id),
        )
        con.commit()
    finally:
        con.close()


def update_image_tags(asset_id: str, tags: str | None) -> None:
    init_db()
    con = connect()
    try:
        con.execute(
            "UPDATE image_assets SET tags = ? WHERE id = ?",
            (tags, asset_id),
        )
        con.commit()
    finally:
        con.close()


def distinct_categories() -> list[str]:
    init_db()
    con = connect()
    try:
        rows = con.execute("SELECT tags FROM image_assets WHERE tags IS NOT NULL AND tags != ''").fetchall()
        cats: set[str] = set()
        for r in rows:
            raw = r['tags']
            if not isinstance(raw, str):
                continue
            for part in raw.split(','):
                t = part.strip()
                if t:
                    cats.add(t)
        return sorted(cats, key=lambda s: s.lower())
    finally:
        con.close()


def images_for_category(category: str, limit: int = 3) -> list[ImageAsset]:
    init_db()
    cat = (category or '').strip().lower()
    all_imgs = list_images()

    def pick(items: list[ImageAsset]) -> list[ImageAsset]:
        if not items:
            return []
        items = list(items)
        random.shuffle(items)
        return items[: max(0, int(limit))]

    if not cat or cat in {'test', 'random', 'all'}:
        return pick(all_imgs)

    matches: list[ImageAsset] = []
    for img in all_imgs:
        tags = img.tags or ''
        if cat in tags.lower():
            matches.append(img)

    if matches:
        want = max(0, int(limit))
        random.shuffle(matches)
        chosen = matches[:want]
        if len(chosen) >= want or want <= 0:
            return chosen

        chosen_ids = {c.id for c in chosen}
        rest = [img for img in all_imgs if img.id not in chosen_ids]
        random.shuffle(rest)
        chosen.extend(rest[: (want - len(chosen))])
        return chosen

    return pick(all_imgs)
