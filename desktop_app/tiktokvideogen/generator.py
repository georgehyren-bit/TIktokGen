from __future__ import annotations

import os
import random
import shutil
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

from . import db, paths
from .ffmpeg_utils import find_ffmpeg

VIDEO_W = 1080
VIDEO_H = 1920
VIDEO_FPS = 30

X264_PRESET = 'veryfast'
OVERLAY_FOREGROUND_SCALE = 0.65

IMAGE_FULL_DURATION = 2.0
IMAGE_OVERLAY_DURATION = 2.0


def _tiktok_vf() -> str:
    return f"scale={VIDEO_W}:{VIDEO_H}:force_original_aspect_ratio=increase,crop={VIDEO_W}:{VIDEO_H}"


def _p(p: str | Path) -> str:
    return Path(p).resolve().as_posix()


def _filter_path(p: str | Path) -> str:
    s = _p(p)
    # Escape ffmpeg filtergraph special chars used by movie= source parsing.
    s = s.replace('\\', r'\\')
    s = s.replace(':', r'\:')
    s = s.replace("'", r"\'")
    s = s.replace(',', r'\,')
    s = s.replace('[', r'\[').replace(']', r'\]')
    return s


def _run(cmd: list[str], *, cwd: Path) -> subprocess.CompletedProcess[str]:
    kwargs = {
        'capture_output': True,
        'text': True,
        'encoding': 'utf-8',
        'errors': 'replace',
        'cwd': str(cwd),
    }
    if os.name == 'nt':
        kwargs['creationflags'] = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
    return subprocess.run(cmd, **kwargs)


def _copy_font_for_drawtext(*, tmp_dir: Path, font_path: str | Path | None = None) -> str | None:
    try:
        if font_path:
            try:
                src = Path(font_path)
                if src.exists() and src.is_file():
                    suffix = (src.suffix or '.ttf').lower()
                    dest = tmp_dir / f'custom_font{suffix}'
                    shutil.copyfile(str(src), str(dest))
                    return f"tmp/{dest.name}"
            except Exception:
                pass

        win_dir = Path(os.environ.get('WINDIR', r'C:\\Windows'))
        fonts_dir = win_dir / 'Fonts'
        candidates = [
            fonts_dir / 'arial.ttf',
            fonts_dir / 'segoeui.ttf',
            fonts_dir / 'calibri.ttf',
            fonts_dir / 'tahoma.ttf',
            fonts_dir / 'verdana.ttf',
        ]

        src = next((p for p in candidates if p.exists()), None)
        if not src:
            return None

        dest = tmp_dir / src.name
        if not dest.exists():
            shutil.copyfile(str(src), str(dest))

        return f"tmp/{dest.name}"
    except Exception:
        return None


def _write_drawtext_file(p: Path, content: str) -> None:
    normalized = (content or '').replace('\r\n', '\n').replace('\r', '\n')
    with p.open('w', encoding='utf-8', newline='\n') as f:
        f.write(normalized)


def _write_drawtext_lines(*, tmp_dir: Path, prefix: str, content: str) -> list[str]:
    normalized = (content or '').replace('\r\n', '\n').replace('\r', '\n').replace('\ufeff', '')
    lines = [ln.strip() for ln in normalized.split('\n')]
    lines = [ln for ln in lines if ln]

    out: list[str] = []
    for i, line in enumerate(lines):
        p = tmp_dir / f'{prefix}_{i}.txt'
        _write_drawtext_file(p, line)
        out.append(f'tmp/{p.name}')
    return out


def _build_centered_line_filters(
    *,
    text_files: list[str],
    font_opt: str,
    fontsize: int,
    font_color: str,
    stroke_width: int,
    stroke_color: str,
    anchor_ratio: float,
    x_override: float | None = None,
    y_override: float | None = None,
    line_spacing: int = 10,
) -> list[str]:
    if not text_files:
        return []

    count = len(text_files)
    block_h = (count * fontsize) + (max(0, count - 1) * line_spacing)
    start_y = y_override if y_override is not None else (VIDEO_H * anchor_ratio) - block_h
    side_margin = 8
    if x_override is not None:
        x_expr = f'max({side_margin}\\,min({x_override:.2f}\\,w-text_w-{side_margin}))'
    else:
        x_expr = f'max({side_margin}\\,min((w-text_w)/2\\,w-text_w-{side_margin}))'

    filters: list[str] = []
    for i, text_file in enumerate(text_files):
        y = start_y + i * (fontsize + line_spacing)
        filters.append(
            f"drawtext={font_opt}textfile={text_file}:fontsize={fontsize}:fontcolor={font_color}"
            f":borderw={stroke_width}:bordercolor={stroke_color}"
            f":box=0:line_spacing={line_spacing}:x={x_expr}:y={y:.2f}"
        )
    return filters


@dataclass
class GenerateOptions:
    category: str
    music_id: str | None = None  # 'random' or specific id
    intro_id: str | None = None  # 'random' or specific id

    music_path: str | None = None
    intro_path: str | None = None
    image_paths: list[str] | None = None
    font_path: str | None = None

    hook_text: str = 'Wallpapers You Will\nDie For'
    edition_text: str = ''

    hook_font_size: int = 84
    edition_font_size: int = 72
    stroke_width: int = 8
    font_color: str = 'white'
    stroke_color: str = 'black'
    hook_x: float | None = None
    hook_y: float | None = None
    hook_line_spacing: int = 10
    edition_x: float | None = None
    edition_y: float | None = None
    emoji_path: str | None = None
    emoji_size: int = 96
    emoji_x: float | None = None
    emoji_y: float | None = None

    image_count: int = 3

    beat_drop_time: float | None = None


class GeneratorError(RuntimeError):
    pass


def _select_music(music_id: str | None) -> db.MusicAsset | None:
    items = db.list_music()
    if not items:
        return None

    if not music_id or music_id == 'random':
        return random.choice(items)

    for it in items:
        if it.id == music_id:
            return it

    return random.choice(items)


def _select_intro(intro_id: str | None) -> db.IntroAsset | None:
    items = db.list_intros()
    if not items:
        return None

    if not intro_id or intro_id == 'random':
        return random.choice(items)

    for it in items:
        if it.id == intro_id:
            return it

    return random.choice(items)


def generate_video(opts: GenerateOptions) -> Path:
    paths.ensure_dirs()
    db.init_db()

    app_cwd = paths.app_data_dir()
    tmp_dir = app_cwd / 'tmp'
    tmp_dir.mkdir(parents=True, exist_ok=True)

    font_rel = _copy_font_for_drawtext(tmp_dir=tmp_dir, font_path=opts.font_path)

    ffmpeg = find_ffmpeg()

    try:
        image_count = int(opts.image_count)
    except Exception:
        image_count = 3
    image_count = max(3, min(15, image_count))

    if opts.music_path:
        mp = Path(opts.music_path)
        music: db.MusicAsset | None = db.MusicAsset(
            id='temp',
            filename=mp.name,
            stored_path=str(mp),
            beat_drop_time=None,
        )
    elif opts.music_id:
        music = _select_music(opts.music_id)
    else:
        music = None

    if opts.intro_path:
        ip = Path(opts.intro_path)
        intro: db.IntroAsset | None = db.IntroAsset(id='temp', filename=ip.name, stored_path=str(ip))
    elif opts.intro_id:
        intro = _select_intro(opts.intro_id)
    else:
        intro = None

    if opts.image_paths:
        items: list[db.ImageAsset] = []
        for i, raw in enumerate(opts.image_paths):
            if not raw:
                continue
            p = Path(raw)
            items.append(db.ImageAsset(id=f'temp{i}', filename=p.name, stored_path=str(p), tags=None))
        images = items[:image_count]
    else:
        images = db.images_for_category(opts.category, limit=image_count)

    if len(images) < 3:
        raise GeneratorError(f'Need at least 3 images (found {len(images)}).')

    beat_drop_time = 3.0
    if opts.beat_drop_time is not None:
        try:
            beat_drop_time = float(opts.beat_drop_time)
        except Exception:
            beat_drop_time = 3.0
    elif music and music.beat_drop_time is not None:
        try:
            beat_drop_time = float(music.beat_drop_time)
        except Exception:
            beat_drop_time = 3.0

    intro_duration = max(0.5, beat_drop_time)
    images_duration = len(images) * (IMAGE_FULL_DURATION + IMAGE_OVERLAY_DURATION)
    total_duration = intro_duration + images_duration

    hook_lines = _write_drawtext_lines(tmp_dir=tmp_dir, prefix='hook', content=opts.hook_text or '')
    edition_lines = _write_drawtext_lines(tmp_dir=tmp_dir, prefix='edition', content=opts.edition_text or '')

    intro_segment = tmp_dir / 'intro_segment.mp4'

    def intro_vf() -> str:
        font_opt = f"fontfile={font_rel}:" if font_rel else ''
        filters = [_tiktok_vf()]
        filters.extend(
            _build_centered_line_filters(
                text_files=hook_lines,
                font_opt=font_opt,
                fontsize=opts.hook_font_size,
                font_color=opts.font_color,
                stroke_width=opts.stroke_width,
                stroke_color=opts.stroke_color,
                anchor_ratio=0.62,
                x_override=opts.hook_x,
                y_override=opts.hook_y,
                line_spacing=max(0, int(opts.hook_line_spacing)),
            )
        )
        filters.extend(
            _build_centered_line_filters(
                text_files=edition_lines,
                font_opt=font_opt,
                fontsize=opts.edition_font_size,
                font_color=opts.font_color,
                stroke_width=opts.stroke_width,
                stroke_color=opts.stroke_color,
                anchor_ratio=0.78,
                x_override=opts.edition_x,
                y_override=opts.edition_y,
            )
        )
        base_vf = ','.join(filters)
        emoji_path = (opts.emoji_path or '').strip()
        if not emoji_path:
            return base_vf

        try:
            emoji_size = max(24, min(220, int(opts.emoji_size)))
        except Exception:
            emoji_size = 96
        ex = opts.emoji_x if opts.emoji_x is not None else (VIDEO_W * 0.5)
        ey = opts.emoji_y if opts.emoji_y is not None else (VIDEO_H * 0.88)
        ox = max(0.0, ex - (emoji_size / 2.0))
        oy = max(0.0, ey - (emoji_size / 2.0))
        ep = _filter_path(Path(emoji_path))
        return (
            f"{base_vf},format=rgba[base];"
            f"movie='{ep}',scale={emoji_size}:{emoji_size}[emoji];"
            f"[base][emoji]overlay={ox:.2f}:{oy:.2f}"
        )

    # 1) build intro segment
    if intro and Path(intro.stored_path).exists():
        intro_cmd = [
            str(ffmpeg), '-y',
            '-i', _p(intro.stored_path),
            '-t', str(intro_duration),
            '-an',
            '-vf', intro_vf(),
            '-r', str(VIDEO_FPS),
            '-c:v', 'libx264',
            '-preset', X264_PRESET,
            '-crf', '18',
            '-pix_fmt', 'yuv420p',
            _p(intro_segment),
        ]
        res = _run(intro_cmd, cwd=app_cwd)
        if res.returncode != 0:
            raise GeneratorError(f'Intro segment failed: {res.stderr}')
    else:
        # placeholder intro
        placeholder_cmd = [
            str(ffmpeg), '-y',
            '-f', 'lavfi',
            '-i', f'color=c=blue:size={VIDEO_W}x{VIDEO_H}:rate={VIDEO_FPS}:duration={intro_duration}',
            '-vf', intro_vf(),
            '-r', str(VIDEO_FPS),
            '-c:v', 'libx264',
            '-preset', X264_PRESET,
            '-crf', '18',
            '-pix_fmt', 'yuv420p',
            _p(intro_segment),
        ]
        res = _run(placeholder_cmd, cwd=app_cwd)
        if res.returncode != 0:
            raise GeneratorError(f'Intro placeholder failed: {res.stderr}')

    # 2) image segments
    image_videos: list[Path] = []
    for i, img in enumerate(images):
        img_path = Path(img.stored_path)
        full_out = tmp_dir / f'img_{i}_full.mp4'
        overlay_out = tmp_dir / f'img_{i}_overlay.mp4'

        if not img_path.exists():
            # placeholder
            cmd = [
                str(ffmpeg), '-y',
                '-f', 'lavfi',
                '-i', f'color=c=black:size={VIDEO_W}x{VIDEO_H}:rate={VIDEO_FPS}:duration={IMAGE_FULL_DURATION}',
                '-r', str(VIDEO_FPS),
                '-c:v', 'libx264',
                '-preset', X264_PRESET,
                '-crf', '18',
                '-pix_fmt', 'yuv420p',
                _p(full_out),
            ]
        else:
            cmd = [
                str(ffmpeg), '-y',
                '-loop', '1',
                '-i', _p(img_path),
                '-vf', _tiktok_vf(),
                '-t', str(IMAGE_FULL_DURATION),
                '-r', str(VIDEO_FPS),
                '-c:v', 'libx264',
                '-preset', X264_PRESET,
                '-crf', '18',
                '-pix_fmt', 'yuv420p',
                _p(full_out),
            ]

        res = _run(cmd, cwd=app_cwd)
        if res.returncode != 0:
            raise GeneratorError(f'Image segment failed: {img.filename}: {res.stderr}')
        image_videos.append(full_out)

        if not img_path.exists():
            cmd2 = [
                str(ffmpeg), '-y',
                '-f', 'lavfi',
                '-i', f'color=c=black:size={VIDEO_W}x{VIDEO_H}:rate={VIDEO_FPS}:duration={IMAGE_OVERLAY_DURATION}',
                '-t', str(IMAGE_OVERLAY_DURATION),
                '-r', str(VIDEO_FPS),
                '-c:v', 'libx264',
                '-preset', X264_PRESET,
                '-crf', '18',
                '-pix_fmt', 'yuv420p',
                _p(overlay_out),
            ]
        else:
            fg_w = int(VIDEO_W * OVERLAY_FOREGROUND_SCALE)
            fg_h = int(VIDEO_H * OVERLAY_FOREGROUND_SCALE)
            cmd2 = [
                str(ffmpeg), '-y',
                '-f', 'lavfi',
                '-i', f'color=c=black:size={VIDEO_W}x{VIDEO_H}:rate={VIDEO_FPS}:duration={IMAGE_OVERLAY_DURATION}',
                '-loop', '1',
                '-i', _p(img_path),
                '-t', str(IMAGE_OVERLAY_DURATION),
                '-filter_complex', (
                    f"[1:v]split=2[bgsrc][fgsrc];"
                    f"[bgsrc]{_tiktok_vf()},format=rgba,colorchannelmixer=aa=0.25[bg];"
                    f"[0:v][bg]overlay=0:0:format=auto[base];"
                    f"[fgsrc]scale={fg_w}:{fg_h}:force_original_aspect_ratio=decrease,format=rgba[fg];"
                    f"[base][fg]overlay=(W-w)/2:(H-h)/2:format=auto"
                ),
                '-r', str(VIDEO_FPS),
                '-c:v', 'libx264',
                '-preset', X264_PRESET,
                '-crf', '18',
                '-pix_fmt', 'yuv420p',
                _p(overlay_out),
            ]

        res = _run(cmd2, cwd=app_cwd)
        if res.returncode != 0:
            raise GeneratorError(f'Image overlay failed: {img.filename}: {res.stderr}')
        image_videos.append(overlay_out)

    # 3) concat
    list_file = tmp_dir / 'video_list.txt'
    with list_file.open('w', encoding='utf-8') as f:
        f.write(f"file '{_p(intro_segment)}'\n")
        for p in image_videos:
            f.write(f"file '{_p(p)}'\n")

    combined = tmp_dir / f'combined_{int(time.time())}.mp4'
    concat_cmd = [
        str(ffmpeg), '-y',
        '-f', 'concat',
        '-safe', '0',
        '-i', _p(list_file),
        '-c', 'copy',
        _p(combined),
    ]
    res = _run(concat_cmd, cwd=app_cwd)
    if res.returncode != 0:
        concat_cmd2 = [
            str(ffmpeg), '-y',
            '-f', 'concat',
            '-safe', '0',
            '-i', _p(list_file),
            '-r', str(VIDEO_FPS),
            '-c:v', 'libx264',
            '-preset', X264_PRESET,
            '-crf', '18',
            '-pix_fmt', 'yuv420p',
            _p(combined),
        ]
        res2 = _run(concat_cmd2, cwd=app_cwd)
        if res2.returncode != 0:
            raise GeneratorError(f'Concatenation failed: {res.stderr}\n--- fallback ---\n{res2.stderr}')

    # 4) add audio + write final output
    out = paths.generated_dir() / f'tiktok_video_{int(time.time() * 1000)}.mp4'

    if music and Path(music.stored_path).exists():
        final_cmd = [
            str(ffmpeg), '-y',
            '-i', _p(combined),
            '-stream_loop', '-1',
            '-i', _p(music.stored_path),
            '-map', '0:v:0',
            '-map', '1:a:0',
            '-c:v', 'copy',
            '-c:a', 'aac',
            '-b:a', '192k',
            '-shortest',
            '-movflags', '+faststart',
            _p(out),
        ]
    else:
        final_cmd = [
            str(ffmpeg), '-y',
            '-i', _p(combined),
            '-f', 'lavfi',
            '-i', f'sine=frequency=440:duration={total_duration}',
            '-map', '0:v:0',
            '-map', '1:a:0',
            '-c:v', 'copy',
            '-c:a', 'aac',
            '-b:a', '192k',
            '-shortest',
            '-movflags', '+faststart',
            _p(out),
        ]

    res = _run(final_cmd, cwd=app_cwd)
    if res.returncode != 0:
        if music and Path(music.stored_path).exists():
            final_cmd2 = [
                str(ffmpeg), '-y',
                '-i', _p(combined),
                '-stream_loop', '-1',
                '-i', _p(music.stored_path),
                '-map', '0:v:0',
                '-map', '1:a:0',
                '-c:v', 'libx264',
                '-preset', X264_PRESET,
                '-crf', '18',
                '-r', str(VIDEO_FPS),
                '-pix_fmt', 'yuv420p',
                '-c:a', 'aac',
                '-b:a', '192k',
                '-shortest',
                '-movflags', '+faststart',
                _p(out),
            ]
        else:
            final_cmd2 = [
                str(ffmpeg), '-y',
                '-i', _p(combined),
                '-f', 'lavfi',
                '-i', f'sine=frequency=440:duration={total_duration}',
                '-map', '0:v:0',
                '-map', '1:a:0',
                '-c:v', 'libx264',
                '-preset', X264_PRESET,
                '-crf', '18',
                '-r', str(VIDEO_FPS),
                '-pix_fmt', 'yuv420p',
                '-c:a', 'aac',
                '-b:a', '192k',
                '-shortest',
                '-movflags', '+faststart',
                _p(out),
            ]

        res2 = _run(final_cmd2, cwd=app_cwd)
        if res2.returncode != 0:
            raise GeneratorError(f'Final video failed: {res.stderr}\n--- fallback ---\n{res2.stderr}')

    return out


def render_intro_preview(opts: GenerateOptions, *, out_w: int = 360, out_h: int = 640) -> Path:
    paths.ensure_dirs()
    db.init_db()

    app_cwd = paths.app_data_dir()
    tmp_dir = app_cwd / 'tmp'
    tmp_dir.mkdir(parents=True, exist_ok=True)

    font_rel = _copy_font_for_drawtext(tmp_dir=tmp_dir, font_path=opts.font_path)
    ffmpeg = find_ffmpeg()

    if opts.intro_path:
        intro_path: Path | None = Path(opts.intro_path)
    elif opts.intro_id:
        intro_asset = _select_intro(opts.intro_id)
        intro_path = Path(intro_asset.stored_path) if intro_asset else None
    else:
        intro_path = None

    hook_lines = _write_drawtext_lines(tmp_dir=tmp_dir, prefix='hook', content=opts.hook_text or '')
    edition_lines = _write_drawtext_lines(tmp_dir=tmp_dir, prefix='edition', content=opts.edition_text or '')

    def intro_vf() -> str:
        font_opt = f"fontfile={font_rel}:" if font_rel else ''
        filters = [_tiktok_vf()]
        filters.extend(
            _build_centered_line_filters(
                text_files=hook_lines,
                font_opt=font_opt,
                fontsize=opts.hook_font_size,
                font_color=opts.font_color,
                stroke_width=opts.stroke_width,
                stroke_color=opts.stroke_color,
                anchor_ratio=0.62,
                x_override=opts.hook_x,
                y_override=opts.hook_y,
                line_spacing=max(0, int(opts.hook_line_spacing)),
            )
        )
        filters.extend(
            _build_centered_line_filters(
                text_files=edition_lines,
                font_opt=font_opt,
                fontsize=opts.edition_font_size,
                font_color=opts.font_color,
                stroke_width=opts.stroke_width,
                stroke_color=opts.stroke_color,
                anchor_ratio=0.78,
                x_override=opts.edition_x,
                y_override=opts.edition_y,
            )
        )
        base_vf = ','.join(filters)
        emoji_path = (opts.emoji_path or '').strip()
        if not emoji_path:
            return base_vf

        try:
            emoji_size = max(24, min(220, int(opts.emoji_size)))
        except Exception:
            emoji_size = 96
        ex = opts.emoji_x if opts.emoji_x is not None else (VIDEO_W * 0.5)
        ey = opts.emoji_y if opts.emoji_y is not None else (VIDEO_H * 0.88)
        ox = max(0.0, ex - (emoji_size / 2.0))
        oy = max(0.0, ey - (emoji_size / 2.0))
        ep = _filter_path(Path(emoji_path))
        return (
            f"{base_vf},format=rgba[base];"
            f"movie='{ep}',scale={emoji_size}:{emoji_size}[emoji];"
            f"[base][emoji]overlay={ox:.2f}:{oy:.2f}"
        )

    vf = f"{intro_vf()},scale={out_w}:{out_h}"
    out = tmp_dir / f'preview_{int(time.time())}.png'

    if intro_path and intro_path.exists():
        cmd = [
            str(ffmpeg), '-y',
            '-ss', '0',
            '-i', _p(intro_path),
            '-frames:v', '1',
            '-an',
            '-vf', vf,
            _p(out),
        ]
    else:
        cmd = [
            str(ffmpeg), '-y',
            '-f', 'lavfi',
            '-i', f'color=c=blue:size={VIDEO_W}x{VIDEO_H}:rate={VIDEO_FPS}:duration=1',
            '-frames:v', '1',
            '-vf', vf,
            _p(out),
        ]

    res = _run(cmd, cwd=app_cwd)
    if res.returncode != 0:
        raise GeneratorError(f'Preview render failed: {res.stderr}')

    return out


def render_video_thumbnail(video_path: str | Path, *, out_w: int = 96, out_h: int = 170) -> Path:
    paths.ensure_dirs()

    ffmpeg = find_ffmpeg()
    app_cwd = paths.app_data_dir()
    tmp_dir = app_cwd / 'tmp'
    tmp_dir.mkdir(parents=True, exist_ok=True)

    src = Path(video_path)
    if not src.exists():
        raise FileNotFoundError(str(src))

    out = tmp_dir / f'intro_thumb_{int(time.time() * 1000)}.png'
    vf = f'{_tiktok_vf()},scale={out_w}:{out_h}'

    cmd = [
        str(ffmpeg), '-y',
        '-ss', '0',
        '-i', _p(src),
        '-frames:v', '1',
        '-an',
        '-vf', vf,
        _p(out),
    ]
    res = _run(cmd, cwd=app_cwd)
    if res.returncode != 0:
        raise GeneratorError(f'Thumbnail render failed: {res.stderr}')

    return out
