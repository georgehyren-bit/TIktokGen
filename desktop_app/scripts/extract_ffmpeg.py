from __future__ import annotations

import os
import shutil
import subprocess
import zipfile
from pathlib import Path

from shutil import which


def main() -> int:
    repo_root = Path(__file__).resolve().parents[2]
    archive = repo_root / 'ffmpeg.7z'
    archive_zip = repo_root / 'ffmpeg.zip'
    out_root = repo_root / 'vendor' / 'ffmpeg'
    bin_dir = out_root / 'bin'

    ffmpeg_target = bin_dir / 'ffmpeg.exe'
    ffprobe_target = bin_dir / 'ffprobe.exe'

    def works(exe: Path) -> bool:
        try:
            if not exe.exists():
                return False
            p = subprocess.run([str(exe), '-hide_banner', '-version'], capture_output=True, text=True)
            return p.returncode == 0
        except Exception:
            return False

    if works(ffmpeg_target):
        print('ffmpeg already present. vendor/ffmpeg/bin is ready.')
        return 0

    if ffmpeg_target.exists() and not works(ffmpeg_target):
        try:
            ffmpeg_target.unlink(missing_ok=True)
        except Exception:
            pass

    bin_dir.mkdir(parents=True, exist_ok=True)

    def try_copy(src_ffmpeg: Path, src_ffprobe: Path | None) -> bool:
        try:
            shutil.copyfile(str(src_ffmpeg), str(ffmpeg_target))
            if src_ffprobe and src_ffprobe.exists():
                shutil.copyfile(str(src_ffprobe), str(ffprobe_target))
            return works(ffmpeg_target)
        except Exception:
            return False

    p_ffmpeg = which('ffmpeg')
    if p_ffmpeg:
        src_ffmpeg = Path(p_ffmpeg)
        src_ffprobe = Path(which('ffprobe')) if which('ffprobe') else None
        if try_copy(src_ffmpeg, src_ffprobe):
            print('Copied ffmpeg from PATH into vendor/ffmpeg/bin.')
            return 0

    local_app_data = os.environ.get('LOCALAPPDATA')
    if local_app_data:
        pkg_root = Path(local_app_data) / 'Microsoft' / 'WinGet' / 'Packages'
        if pkg_root.exists():
            for candidate in pkg_root.rglob('ffmpeg.exe'):
                try:
                    if 'ffmpeg' not in candidate.as_posix().lower():
                        continue
                    src_ffprobe = candidate.parent / 'ffprobe.exe'
                    if try_copy(candidate, src_ffprobe if src_ffprobe.exists() else None):
                        print(f'Copied ffmpeg from WinGet packages: {candidate}')
                        return 0
                except Exception:
                    continue

    if not archive.exists() and not archive_zip.exists():
        raise FileNotFoundError(
            f"Missing archive. Expected {archive} (preferred) or {archive_zip}. "
            f"Alternatively, place ffmpeg.exe (and optionally ffprobe.exe) into {bin_dir}."
        )

    tmp_extract = out_root / '_extract_tmp'
    if tmp_extract.exists():
        shutil.rmtree(tmp_extract, ignore_errors=True)

    tmp_extract.mkdir(parents=True, exist_ok=True)

    if archive_zip.exists() and not archive.exists():
        print(f'Extracting {archive_zip} -> {tmp_extract}')
        with zipfile.ZipFile(archive_zip, 'r') as z:
            z.extractall(path=tmp_extract)
    else:
        try:
            try:
                import py7zr
                from py7zr.exceptions import Bad7zFile
            except ModuleNotFoundError:
                shutil.rmtree(tmp_extract, ignore_errors=True)
                raise RuntimeError(
                    'py7zr is not installed. Either install it (py -m pip install py7zr) '
                    f'or place ffmpeg.exe directly into: {bin_dir}'
                )

            print(f'Extracting {archive} -> {tmp_extract}')
            with py7zr.SevenZipFile(archive, mode='r') as z:
                z.extractall(path=tmp_extract)
        except Bad7zFile:
            shutil.rmtree(tmp_extract, ignore_errors=True)
            raise RuntimeError(
                f"{archive} is not a valid 7z archive (corrupted or truncated). "
                f"Fix options:\n"
                f"1) Replace ffmpeg.7z with a valid archive and rerun this script.\n"
                f"2) Put ffmpeg.exe and ffprobe.exe directly into: {bin_dir}"
            )

    ffmpeg_exe = None
    ffprobe_exe = None
    for p in tmp_extract.rglob('ffmpeg.exe'):
        ffmpeg_exe = p
        break
    for p in tmp_extract.rglob('ffprobe.exe'):
        ffprobe_exe = p
        break

    if not ffmpeg_exe:
        raise RuntimeError('Could not find ffmpeg.exe inside ffmpeg.7z')

    print(f'Found ffmpeg: {ffmpeg_exe}')
    shutil.copyfile(str(ffmpeg_exe), str(ffmpeg_target))

    if ffprobe_exe:
        print(f'Found ffprobe: {ffprobe_exe}')
        shutil.copyfile(str(ffprobe_exe), str(ffprobe_target))

    shutil.rmtree(tmp_extract, ignore_errors=True)

    if not works(ffmpeg_target):
        raise RuntimeError(f'ffmpeg.exe was copied but does not run: {ffmpeg_target}')

    print('Done. vendor/ffmpeg/bin is ready.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
