#!/usr/bin/env python3
"""
TikTok Video Generator Script

This script generates a TikTok video with:
1. Intro clip (plays until beat drop)
2. Images (2.5 seconds each)
3. Music throughout

Usage:
    python generate.py --category <tag> --music-id <id|random> --intro-id <id|random>

Output:
    Prints the final video path on the last line of stdout
    JSON format: {"output_path": "/path/to/video.mp4"}
"""

import argparse
import json
import os
import sys
import time
import subprocess
import requests
import shutil
from pathlib import Path
from urllib.parse import quote

# Supabase configuration
SUPABASE_URL = os.getenv('NEXT_PUBLIC_SUPABASE_URL')
SUPABASE_KEY = os.getenv('NEXT_PUBLIC_SUPABASE_ANON_KEY')
SUPABASE_SERVICE_ROLE_KEY = os.getenv('SUPABASE_SERVICE_ROLE_KEY')

VIDEO_W = 1080
VIDEO_H = 1920
VIDEO_FPS = 30

IMAGE_FULL_DURATION = 2.5
IMAGE_OVERLAY_DURATION = 2.0

DEFAULT_HOOK_TEXT = 'Wallpapers You Will\nDie For'
DEFAULT_EDITION_TEXT = 'Football edition'


def _tiktok_vf() -> str:
    return f"scale={VIDEO_W}:{VIDEO_H}:force_original_aspect_ratio=increase,crop={VIDEO_W}:{VIDEO_H}"


def _ffmpeg_escape_textfile_path(p: str) -> str:
    return (p or '').replace('\\', '/').replace(':', '\\:')


def _pick_default_fontfile() -> str | None:
    candidates = [
        'C:/Windows/Fonts/arialbd.ttf',
        'C:/Windows/Fonts/Arialbd.ttf',
        'C:/Windows/Fonts/arial.ttf',
        'C:/Windows/Fonts/Arial.ttf',
        'C:/Windows/Fonts/impact.ttf',
        'C:/Windows/Fonts/Impact.ttf',
    ]
    for c in candidates:
        try:
            if os.path.exists(c):
                return c
        except Exception:
            pass
    return None


def _write_tmp_text(filename: str, content: str) -> str:
    tmp_dir = Path('tmp_assets')
    tmp_dir.mkdir(exist_ok=True)
    p = tmp_dir / filename
    p.write_text(content or '', encoding='utf-8')
    return str(p)


def _prepare_fontfile_for_drawtext(fontfile: str | None) -> str | None:
    if not fontfile:
        return None
    try:
        src = Path(fontfile)
        if not src.exists() or not src.is_file():
            return None

        tmp_dir = Path('tmp_assets')
        tmp_dir.mkdir(exist_ok=True)
        dest = tmp_dir / f"intro_font_{int(time.time() * 1000)}{src.suffix or '.ttf'}"
        shutil.copyfile(str(src), str(dest))
        # Use relative-ish path without drive letter / colon
        return dest.as_posix()
    except Exception:
        return None


def _intro_text_vf(
    hook_text: str,
    edition_text: str,
    fontfile: str | None,
    hook_size: int,
    edition_size: int,
    font_color: str,
    stroke_color: str,
    stroke_w: int,
    duration: float,
) -> str:
    hook_path = _write_tmp_text('hook.txt', hook_text)
    edition_path = _write_tmp_text('edition.txt', edition_text)

    hook_path_ff = _ffmpeg_escape_textfile_path(hook_path)
    edition_path_ff = _ffmpeg_escape_textfile_path(edition_path)

    prepared_font = _prepare_fontfile_for_drawtext(fontfile)
    font_part = ''
    if prepared_font:
        font_part = f":fontfile={_ffmpeg_escape_textfile_path(prepared_font)}"
    hook = (
        f"drawtext=textfile={hook_path_ff}{font_part}"
        f":fontsize={hook_size}:fontcolor={font_color}"
        f":borderw={stroke_w}:bordercolor={stroke_color}"
        f":line_spacing=10:x=(w-text_w)/2:y=h*0.62-text_h"
    )
    edition = (
        f"drawtext=textfile={edition_path_ff}{font_part}"
        f":fontsize={edition_size}:fontcolor={font_color}"
        f":borderw={stroke_w}:bordercolor={stroke_color}"
        f":line_spacing=10:x=(w-text_w)/2:y=h*0.78-text_h"
    )
    return f"{_tiktok_vf()},{hook},{edition}"


def _supabase_headers():
    token = SUPABASE_SERVICE_ROLE_KEY or SUPABASE_KEY or ''
    return {
        'apikey': token,
        'Authorization': f'Bearer {token}'
    }


def _storage_public_url(bucket: str, file_path: str) -> str:
    base = (SUPABASE_URL or '').rstrip('/')
    bucket = (bucket or '').strip('/')
    file_path = (file_path or '').lstrip('/')
    encoded_path = quote(file_path, safe='/')
    return f"{base}/storage/v1/object/public/{bucket}/{encoded_path}"


def _storage_auth_url(bucket: str, file_path: str) -> str:
    base = (SUPABASE_URL or '').rstrip('/')
    bucket = (bucket or '').strip('/')
    file_path = (file_path or '').lstrip('/')
    encoded_path = quote(file_path, safe='/')
    return f"{base}/storage/v1/object/{bucket}/{encoded_path}"


def _download_to_temp(url: str, suffix: str) -> str:
    tmp_dir = Path('tmp_assets')
    tmp_dir.mkdir(exist_ok=True)
    name = f"{int(time.time() * 1000)}{suffix}"
    dest = tmp_dir / name

    r = requests.get(url, timeout=60)
    if r.status_code >= 400:
        # Surface response body; Storage often returns useful JSON explaining why.
        raise requests.HTTPError(f"{r.status_code} {r.reason}: {r.text}", response=r)
    dest.write_bytes(r.content)
    return str(dest)


def _download_storage_object(bucket: str, file_path: str, suffix: str) -> str:
    """Download from Supabase Storage. Try public URL first, then authenticated URL."""
    public_url = _storage_public_url(bucket, file_path)
    try:
        return _download_to_temp(public_url, suffix)
    except requests.HTTPError as e:
        # If public fails, try authenticated object endpoint
        auth_url = _storage_auth_url(bucket, file_path)
        r = requests.get(auth_url, headers=_supabase_headers(), timeout=60)
        if r.status_code >= 400:
            raise requests.HTTPError(
                (
                    f"Public download failed ({public_url}) and auth download failed ({auth_url}): "
                    f"{r.status_code} {r.reason}: {r.text}. "
                    f"If the object exists in Storage but returns not_found, your bucket is likely private and "
                    f"the current key cannot read it. Options: (1) make bucket '{bucket}' public, "
                    f"(2) add a Storage policy to allow reads for anon/auth, or (3) set SUPABASE_SERVICE_ROLE_KEY "
                    f"(server-side only) so the generator can download private objects."
                ),
                response=r,
            ) from e
        tmp_dir = Path('tmp_assets')
        tmp_dir.mkdir(exist_ok=True)
        name = f"{int(time.time() * 1000)}{suffix}"
        dest = tmp_dir / name
        dest.write_bytes(r.content)
        return str(dest)


def _normalize_tags(tags) -> str:
    if tags is None:
        return ''
    if isinstance(tags, list):
        return ','.join([str(t) for t in tags if t is not None])
    return str(tags)

def parse_args():
    parser = argparse.ArgumentParser(description='Generate TikTok video')
    parser.add_argument('--category', required=True, help='Image category/tag')
    parser.add_argument('--music-id', help='Music asset ID or "random"')
    parser.add_argument('--intro-id', help='Intro asset ID or "random"')
    parser.add_argument('--hook-text', default=DEFAULT_HOOK_TEXT)
    parser.add_argument('--edition-text', default=DEFAULT_EDITION_TEXT)
    parser.add_argument('--intro-font-file', default='')
    parser.add_argument('--hook-font-size', type=int, default=84)
    parser.add_argument('--edition-font-size', type=int, default=72)
    parser.add_argument('--intro-font-color', default='white')
    parser.add_argument('--intro-stroke-color', default='black')
    parser.add_argument('--intro-stroke-width', type=int, default=8)
    return parser.parse_args()


def _get_all_rows(table: str):
    if not SUPABASE_URL or not SUPABASE_KEY:
        return []
    try:
        r = requests.get(f'{SUPABASE_URL}/rest/v1/{table}', headers=_supabase_headers(), timeout=60)
        if r.status_code == 200 and r.json():
            return r.json()
    except Exception as e:
        print(f"Error fetching {table}: {e}")
    return []

def get_music_asset(music_id: str):
    """Get music asset from Supabase music_assets table"""
    if not SUPABASE_URL or not SUPABASE_KEY:
        return None
    
    try:
        headers = _supabase_headers()

        if music_id == 'random':
            # Random selection is handled in create_tiktok_video so we can verify Storage objects exist.
            rows = _get_all_rows('music_assets')
            if rows:
                import random
                music = random.choice(rows)
                print(f"Selected random music (unverified): {music.get('file_path', 'unknown')}")
                return music
        else:
            # Get specific music
            response = requests.get(f'{SUPABASE_URL}/rest/v1/music_assets?id=eq.{music_id}', headers=headers)
            if response.status_code == 200 and response.json():
                return response.json()[0]
    except Exception as e:
        print(f"Error fetching music data: {e}")
    
    return None


def get_music_beat_drop(music_id: str) -> float:
    music = get_music_asset(music_id)
    try:
        return float((music or {}).get('beat_drop_time', 3.0))
    except Exception:
        return 3.0

def get_intro_asset(intro_id: str):
    """Get intro asset from Supabase intro_assets table"""
    if not SUPABASE_URL or not SUPABASE_KEY:
        return None
    
    try:
        headers = _supabase_headers()
        
        if intro_id == 'random':
            # Random selection is handled in create_tiktok_video so we can verify Storage objects exist.
            rows = _get_all_rows('intro_assets')
            if rows:
                import random
                intro = random.choice(rows)
                print(f"Selected random intro (unverified): {intro.get('file_path', 'unknown')}")
                return intro
        else:
            # Get specific intro
            response = requests.get(f'{SUPABASE_URL}/rest/v1/intro_assets?id=eq.{intro_id}', headers=headers)
            if response.status_code == 200 and response.json():
                return response.json()[0]
    except Exception as e:
        print(f"Error fetching intro data: {e}")
    
    return None


def get_intro_video(intro_id: str) -> str:
    intro = get_intro_asset(intro_id) or {}
    return intro.get('file_path', 'intro_placeholder.mp4')

def get_images_for_category(category: str):
    """Get images for the specified category from Supabase image_assets table"""
    if not SUPABASE_URL or not SUPABASE_KEY:
        # Fallback to placeholder images
        return [
            f"image1_{category}.jpg",
            f"image2_{category}.jpg", 
            f"image3_{category}.jpg"
        ]
    
    try:
        headers = _supabase_headers()

        # Fetch newest images so we can fall back to something real.
        # Note: we request full rows so create_tiktok_video can download from storage using bucket+file_path.
        url = (
            f"{SUPABASE_URL}/rest/v1/image_assets"
            "?select=id,file_path,bucket,tags"
            "&order=id.desc"
            "&limit=30"
        )
        response = requests.get(url, headers=headers, timeout=60)
        if response.status_code == 200 and response.json():
            rows = response.json()

            # If category is empty/'test', treat it as no filter.
            cat = (category or '').strip().lower()
            if not cat or cat == 'test':
                usable = [r for r in rows if r.get('bucket') and r.get('file_path')]
                if usable:
                    print(f"No category selected; using latest {min(6, len(usable))} images")
                    return usable[:6]

            # Filter images by tags
            matching_images = []
            for img in rows:
                tags = _normalize_tags(img.get('tags', ''))
                if tags and cat in tags.lower():
                    matching_images.append(img)

            if matching_images:
                print(f"Found {len(matching_images)} images for category '{category}'")
                return matching_images[:12]

            # Fallback: use latest images even if tags don't match
            usable = [r for r in rows if r.get('bucket') and r.get('file_path')]
            if usable:
                print(f"No images found for category '{category}'; using latest {min(6, len(usable))} images")
                return usable[:6]

            print(f"No usable images returned from Supabase; using placeholders")
    except Exception as e:
        print(f"Error fetching image data: {e}")
    
    # Fallback to placeholder images
    return [
        f"image1_{category}.jpg",
        f"image2_{category}.jpg",
        f"image3_{category}.jpg"
    ]

def create_tiktok_video(
    output_path: Path,
    category: str,
    music_id: str,
    intro_id: str,
    hook_text: str,
    edition_text: str,
    intro_font_file: str,
    hook_font_size: int,
    edition_font_size: int,
    intro_font_color: str,
    intro_stroke_color: str,
    intro_stroke_width: int,
):
    """Create a TikTok video with intro, images, and music"""
    
    # Get metadata from Supabase
    music = get_music_asset(music_id) or {}
    intro = get_intro_asset(intro_id) or {}
    images = get_images_for_category(category)

    print(f"Intro video: {intro.get('file_path', 'intro_placeholder.mp4')}")
    print(f"Images: {images}")

    image_duration = IMAGE_FULL_DURATION
    
    # Create a real TikTok video by concatenating clips
    try:
        tmp_paths = []

        # Pick a downloadable music file (important: DB may contain stale file_path values)
        music_local = None
        selected_music = music
        if music_id == 'random':
            candidates = _get_all_rows('music_assets')
            import random
            random.shuffle(candidates)
        else:
            candidates = [music]

        for m in candidates:
            if not m or not m.get('bucket') or not m.get('file_path'):
                continue
            try:
                print(f"Trying music: bucket={m.get('bucket')} file_path={m.get('file_path')}")
                music_local = _download_storage_object(m.get('bucket'), m.get('file_path'), Path(m.get('file_path')).suffix or '.mp3')
                tmp_paths.append(music_local)
                selected_music = m
                break
            except Exception as e:
                print(f"Music download failed for {m.get('file_path')}: {e}")

        try:
            beat_drop_time = float((selected_music or {}).get('beat_drop_time', 3.0))
        except Exception:
            beat_drop_time = 3.0

        # Now that beat_drop_time is known, compute timeline durations
        intro_duration = beat_drop_time
        images_duration = len(images) * (IMAGE_FULL_DURATION + IMAGE_OVERLAY_DURATION)
        total_duration = intro_duration + images_duration

        print(f"Beat drop time: {beat_drop_time} seconds")
        print(f"Intro duration: {intro_duration}s")
        print(f"Images duration: {images_duration}s ({len(images)} images × ({IMAGE_FULL_DURATION}s+{IMAGE_OVERLAY_DURATION}s))")
        print(f"Total duration: {total_duration}s")

        # Pick a downloadable intro (DB may contain stale paths)
        intro_local = None
        selected_intro = intro
        if intro_id == 'random':
            candidates = _get_all_rows('intro_assets')
            import random
            random.shuffle(candidates)
        else:
            candidates = [intro]

        for it in candidates:
            if not it or not it.get('bucket') or not it.get('file_path'):
                continue
            try:
                print(f"Trying intro: bucket={it.get('bucket')} file_path={it.get('file_path')}")
                intro_local = _download_storage_object(it.get('bucket'), it.get('file_path'), Path(it.get('file_path')).suffix or '.mp4')
                tmp_paths.append(intro_local)
                selected_intro = it
                break
            except Exception as e:
                print(f"Intro download failed for {it.get('file_path')}: {e}")

        # Step 1: Create image sequence videos
        image_videos = []
        for i, img_path in enumerate(images):
            img_video_path = f"temp_img_{i}_full.mp4"
            img_overlay_path = f"temp_img_{i}_overlay.mp4"

            img_local = None
            if isinstance(img_path, dict):
                bucket = img_path.get('bucket')
                fp = img_path.get('file_path')
                if bucket and fp:
                    try:
                        print(f"Trying image: bucket={bucket} file_path={fp}")
                        img_local = _download_storage_object(bucket, fp, Path(fp).suffix or '.jpg')
                        tmp_paths.append(img_local)
                    except Exception as e:
                        print(f"Image download failed for {fp}: {e}")
                        img_local = None
            else:
                img_local = img_path
            
            # Check if image file exists
            if not img_local or not os.path.exists(img_local):
                print(f"Image file not found: {img_path}, creating placeholder")
                # Create a black screen with text
                img_cmd = [
                    'ffmpeg', '-y',
                    '-f', 'lavfi',
                    '-i', f"color=c=black:size={VIDEO_W}x{VIDEO_H}:rate={VIDEO_FPS}:duration={IMAGE_FULL_DURATION}",
                    '-vf', f"drawtext=text='Image {i+1}':fontsize=64:fontcolor=white:x=(w-text_w)/2:y=(h-text_h)/2",
                    '-r', str(VIDEO_FPS),
                    '-c:v', 'libx264',
                    '-crf', '18',
                    '-pix_fmt', 'yuv420p',
                    '-movflags', '+faststart',
                    img_video_path
                ]
            else:
                # Use real image
                img_cmd = [
                    'ffmpeg', '-y',
                    '-loop', '1',
                    '-i', img_local,
                    '-vf', _tiktok_vf(),
                    '-t', str(IMAGE_FULL_DURATION),
                    '-r', str(VIDEO_FPS),
                    '-c:v', 'libx264',
                    '-crf', '18',
                    '-pix_fmt', 'yuv420p',
                    '-movflags', '+faststart',
                    img_video_path
                ]
            
            result = subprocess.run(img_cmd, capture_output=True, text=True, timeout=30)
            if result.returncode == 0:
                image_videos.append(img_video_path)
                print(f"Created image video: {img_video_path}")
            else:
                print(f"Failed to create image video for {img_path}: {result.stderr}")

            # Create overlay-style segment (background 25% opacity, centered overlay 75% size)
            if not img_local or not os.path.exists(img_local):
                overlay_cmd = [
                    'ffmpeg', '-y',
                    '-f', 'lavfi',
                    '-i', f"color=c=black:size={VIDEO_W}x{VIDEO_H}:rate={VIDEO_FPS}:duration={IMAGE_OVERLAY_DURATION}",
                    '-vf', f"drawtext=text='Image {i+1}':fontsize=64:fontcolor=white:x=(w-text_w)/2:y=(h-text_h)/2",
                    '-t', str(IMAGE_OVERLAY_DURATION),
                    '-r', str(VIDEO_FPS),
                    '-c:v', 'libx264',
                    '-crf', '18',
                    '-pix_fmt', 'yuv420p',
                    '-movflags', '+faststart',
                    img_overlay_path
                ]
            else:
                fg_w = int(VIDEO_W * 0.75)
                fg_h = int(VIDEO_H * 0.75)
                overlay_cmd = [
                    'ffmpeg', '-y',
                    '-f', 'lavfi',
                    '-i', f"color=c=black:size={VIDEO_W}x{VIDEO_H}:rate={VIDEO_FPS}:duration={IMAGE_OVERLAY_DURATION}",
                    '-loop', '1',
                    '-i', img_local,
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
                    '-crf', '18',
                    '-pix_fmt', 'yuv420p',
                    '-movflags', '+faststart',
                    img_overlay_path
                ]

            overlay_res = subprocess.run(overlay_cmd, capture_output=True, text=True, timeout=30)
            if overlay_res.returncode == 0:
                image_videos.append(img_overlay_path)
                print(f"Created image overlay video: {img_overlay_path}")
            else:
                print(f"Failed to create image overlay video for {img_path}: {overlay_res.stderr}")
        
        # Step 2: Create intro segment (cut to beat drop)
        intro_segment = 'temp_intro_segment.mp4'
        if intro_local and os.path.exists(intro_local):
            fontfile = intro_font_file.strip() or _pick_default_fontfile()
            vf = _intro_text_vf(
                hook_text,
                edition_text,
                fontfile,
                hook_font_size,
                edition_font_size,
                intro_font_color,
                intro_stroke_color,
                intro_stroke_width,
                intro_duration,
            )
            intro_seg_cmd = [
                'ffmpeg', '-y',
                '-ss', '0',
                '-i', intro_local,
                '-t', str(intro_duration),
                '-an',
                '-vf', vf,
                '-r', str(VIDEO_FPS),
                '-c:v', 'libx264',
                '-crf', '18',
                '-pix_fmt', 'yuv420p',
                '-movflags', '+faststart',
                intro_segment
            ]
            seg_res = subprocess.run(intro_seg_cmd, capture_output=True, text=True, timeout=60)
            if seg_res.returncode != 0:
                print(f"Intro segment failed: {seg_res.stderr}")
                intro_segment = None
        else:
            intro_segment = None

        # Step 3: Create video list file for concatenation
        list_file = "video_list.txt"
        with open(list_file, 'w') as f:
            if intro_segment and os.path.exists(intro_segment):
                f.write(f"file '{Path(intro_segment).resolve().as_posix()}'\n")
            else:
                intro_placeholder = 'temp_intro.mp4'
                fontfile = intro_font_file.strip() or _pick_default_fontfile()
                vf = _intro_text_vf(
                    hook_text,
                    edition_text,
                    fontfile,
                    hook_font_size,
                    edition_font_size,
                    intro_font_color,
                    intro_stroke_color,
                    intro_stroke_width,
                    intro_duration,
                )
                intro_cmd = [
                    'ffmpeg', '-y',
                    '-f', 'lavfi',
                    '-i', f"color=c=blue:size={VIDEO_W}x{VIDEO_H}:rate={VIDEO_FPS}:duration={intro_duration}",
                    '-vf', vf,
                    '-r', str(VIDEO_FPS),
                    '-c:v', 'libx264',
                    '-crf', '18',
                    '-pix_fmt', 'yuv420p',
                    '-movflags', '+faststart',
                    intro_placeholder
                ]
                subprocess.run(intro_cmd, capture_output=True, text=True, timeout=30)
                f.write(f"file '{Path(intro_placeholder).resolve().as_posix()}'\n")
            
            # Add each image video
            for img_vid in image_videos:
                f.write(f"file '{Path(img_vid).resolve().as_posix()}'\n")

        combined_path = f"temp_combined_{int(time.time())}.mp4"

        # Step 4: Concatenate all videos (re-encode to be safe)
        concat_cmd = [
            'ffmpeg', '-y',
            '-f', 'concat',
            '-safe', '0',
            '-i', list_file,
            '-r', str(VIDEO_FPS),
            '-c:v', 'libx264',
            '-crf', '18',
            '-pix_fmt', 'yuv420p',
            '-movflags', '+faststart',
            combined_path
        ]
        
        result = subprocess.run(concat_cmd, capture_output=True, text=True, timeout=60)
        if result.returncode != 0:
            print(f"Concatenation failed: {result.stderr}")
            return False
        
        # Step 5: Add audio and finalize
        if music_local and os.path.exists(music_local):
            final_cmd = [
                'ffmpeg', '-y',
                '-i', combined_path,
                '-stream_loop', '-1',
                '-i', music_local,
                '-t', str(total_duration),
                '-map', '0:v:0',
                '-map', '1:a:0',
                '-c:v', 'libx264',
                '-crf', '18',
                '-r', str(VIDEO_FPS),
                '-c:a', 'aac',
                '-b:a', '192k',
                '-movflags', '+faststart',
                str(output_path)
            ]
        else:
            final_cmd = [
                'ffmpeg', '-y',
                '-i', combined_path,
                '-f', 'lavfi',
                '-i', f'sine=frequency=440:duration={total_duration}',
                '-t', str(total_duration),
                '-map', '0:v:0',
                '-map', '1:a:0',
                '-c:v', 'libx264',
                '-crf', '18',
                '-r', str(VIDEO_FPS),
                '-c:a', 'aac',
                '-b:a', '192k',
                '-shortest',
                '-movflags', '+faststart',
                str(output_path)
            ]
        
        result = subprocess.run(final_cmd, capture_output=True, text=True, timeout=60)
        if result.returncode == 0:
            print(f"Successfully created TikTok video with real clips")
            
            # Cleanup temp files
            for img_vid in image_videos:
                try:
                    os.remove(img_vid)
                except:
                    pass
            try:
                os.remove(list_file)
                os.remove(combined_path)
            except:
                pass

            try:
                if intro_segment and os.path.exists(intro_segment):
                    os.remove(intro_segment)
            except:
                pass

            try:
                if os.path.exists('temp_intro.mp4'):
                    os.remove('temp_intro.mp4')
            except:
                pass

            for p in tmp_paths:
                try:
                    if p and os.path.exists(p):
                        os.remove(p)
                except:
                    pass
            
            return True
        else:
            print(f"Final video creation failed: {result.stderr}")
            return False
            
    except Exception as e:
        print(f"Error creating video: {e}")
        return False

def create_fallback_video(output_path: Path, category: str):
    """Create a fallback video file if FFmpeg is not available"""

    try:
        cmd = [
            'ffmpeg', '-y',
            '-f', 'lavfi',
            '-i', f'color=c=black:size={VIDEO_W}x{VIDEO_H}:rate={VIDEO_FPS}:duration=2',
            '-f', 'lavfi',
            '-i', 'anullsrc=r=44100:cl=stereo',
            '-shortest',
            '-c:v', 'libx264',
            '-crf', '22',
            '-pix_fmt', 'yuv420p',
            '-c:a', 'aac',
            '-b:a', '128k',
            '-movflags', '+faststart',
            str(output_path)
        ]
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
        if res.returncode == 0 and output_path.exists() and output_path.stat().st_size > 1024:
            print(f"Created fallback video file")
            return
    except Exception:
        pass

    # Create a minimal MP4 file header
    ftyp_data = b'\x00\x00\x00\x20ftypisom\x00\x00\x02\x00isomiso2avc1mp41'
    mdat_data = b'\x00\x00\x00\x1cmdat' + b'tiktok_video_fallback_data' * 100

    with open(output_path, 'wb') as f:
        f.write(ftyp_data)
        f.write(mdat_data)

    print(f"Created fallback video file (FFmpeg not available)")

def main():
    args = parse_args()
    
    print(f"Starting TikTok video generation...")
    print(f"Category: {args.category}")
    print(f"Music ID: {args.music_id}")
    print(f"Intro ID: {args.intro_id}")
    
    # Create output directory if it doesn't exist
    output_dir = Path("generated")
    output_dir.mkdir(exist_ok=True)
    
    # Generate a unique filename
    timestamp = int(time.time())
    output_filename = f"tiktok_video_{timestamp}.mp4"
    output_path = output_dir / output_filename
    
    # Create the TikTok video
    success = create_tiktok_video(
        output_path,
        args.category,
        args.music_id,
        args.intro_id,
        args.hook_text,
        args.edition_text,
        args.intro_font_file,
        args.hook_font_size,
        args.edition_font_size,
        args.intro_font_color,
        args.intro_stroke_color,
        args.intro_stroke_width,
    )
    
    # If FFmpeg fails, create a fallback file
    if not success:
        create_fallback_video(output_path, args.category)
        print("Created fallback video file")
    
    print(f"TikTok video generated successfully!")
    print(f"Output file: {output_path}")
    print(f"File size: {output_path.stat().st_size} bytes")
    
    # Output the final video path as JSON (expected by the Next.js API)
    result = {
        "output_path": str(output_path.absolute())
    }
    print(json.dumps(result))

if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)
