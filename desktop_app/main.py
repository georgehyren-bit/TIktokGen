
from __future__ import annotations

import datetime
import os
import random
import shutil
import sys
import threading
import time
import traceback
from collections import deque
from pathlib import Path

import ttkbootstrap as tb
from ttkbootstrap.constants import BOTH, END, LEFT, RIGHT, X, Y
from tkinter import PhotoImage, filedialog, messagebox
import tkinter.font as tkfont

from tiktokvideogen import db, paths, settings, storage
from tiktokvideogen.generator import VIDEO_H, VIDEO_W, GenerateOptions, generate_video, render_intro_preview, render_video_thumbnail
from tiktokvideogen.updater import (
    download_installer,
    fetch_latest_manifest,
    fetch_latest_release,
    is_newer,
    run_installer,
)
from tiktokvideogen.version import APP_VERSION, GITHUB_REPO, UPDATE_MANIFEST_URL


def _log_exception(context: str, exc: BaseException) -> None:
    try:
        log_dir = paths.app_data_dir() / 'logs'
        log_dir.mkdir(parents=True, exist_ok=True)
        log_path = log_dir / 'app.log'
        ts = datetime.datetime.now().isoformat(timespec='seconds')
        tb = ''.join(traceback.format_exception(type(exc), exc, exc.__traceback__))
        with log_path.open('a', encoding='utf-8', errors='ignore') as f:
            f.write(f'[{ts}] {context}\n{tb}\n')
    except Exception:
        pass


class App(tb.Window):
    def __init__(self) -> None:
        super().__init__(themename='darkly')
        self.title(f'TikTokVideoGen v{APP_VERSION}')
        self.geometry('1120x720')

        paths.ensure_dirs()
        db.init_db()

        self.current_output: Path | None = None

        root = tb.Frame(self, padding=12)
        root.pack(fill=BOTH, expand=True)

        sidebar = tb.Frame(root, width=200)
        sidebar.pack(side=LEFT, fill=Y)

        main = tb.Frame(root)
        main.pack(side=LEFT, fill=BOTH, expand=True, padx=(12, 0))

        tb.Label(sidebar, text='TikTokVideoGen', font=('Segoe UI', 14, 'bold')).pack(fill=X, pady=(0, 12))

        self.pages: dict[str, tb.Frame] = {
            'music': MusicPage(main, self),
            'intros': IntrosPage(main, self),
            'images': ImagesPage(main, self),
            'hook_db': HookDbPage(main, self),
            'edition_db': EditionDbPage(main, self),
            'create': CreatePage(main, self),
            'temp_create': TempCreatePage(main, self),
            'batch_create': BatchCreatePage(main, self),
        }

        def nav(title: str, key: str) -> None:
            tb.Button(sidebar, text=title, bootstyle='secondary', command=lambda: self.show_page(key)).pack(
                fill=X, pady=6
            )

        nav('Create Video', 'create')
        nav('Temporary Generator', 'temp_create')
        nav('Batch Generator', 'batch_create')
        tb.Button(sidebar, text='Check for Updates', bootstyle='info', command=self.check_for_updates).pack(
            fill=X, pady=(18, 6)
        )
        nav('Music', 'music')
        nav('Intros', 'intros')
        nav('Images', 'images')
        tb.Label(sidebar, text='Databases', font=('Segoe UI', 10, 'bold')).pack(fill=X, pady=(12, 2))
        nav('Hook DB (Batch only)', 'hook_db')
        nav('Edition DB (Batch only)', 'edition_db')

        for p in self.pages.values():
            p.pack_forget()

        self.show_page('create')

    def show_page(self, key: str) -> None:
        for k, p in self.pages.items():
            if k == key:
                p.pack(fill=BOTH, expand=True)
            else:
                p.pack_forget()

        page = self.pages.get(key)
        if page is not None and hasattr(page, 'refresh'):
            try:
                getattr(page, 'refresh')()
            except Exception as e:
                _log_exception(f'page.refresh failed: {key}', e)
                messagebox.showerror('Error', f'An error occurred while loading this page:\n\n{e}')

    def check_for_updates(self) -> None:
        if not messagebox.askyesno('Update', 'Check for updates now?'):
            return

        dl_state: dict[str, object] = {
            'win': None,
            'label': None,
            'bar': None,
            'status': None,
        }

        def close_progress() -> None:
            win = dl_state.get('win')
            if win is None:
                return
            try:
                if getattr(win, 'winfo_exists', lambda: False)():
                    win.destroy()
            except Exception:
                pass
            dl_state['win'] = None

        def show_progress(title: str) -> None:
            if dl_state.get('win') is not None:
                return

            win = tb.Toplevel(self)
            win.title(title)
            win.geometry('460x140')
            win.resizable(False, False)
            win.transient(self)
            win.grab_set()

            frame = tb.Frame(win, padding=12)
            frame.pack(fill=BOTH, expand=True)

            label = tb.Label(frame, text='Preparing download...')
            label.pack(fill=X, pady=(0, 8))

            status = tb.StringVar(value='0%')
            bar = tb.Progressbar(frame, orient='horizontal', mode='determinate', maximum=100, value=0)
            bar.pack(fill=X, pady=(0, 8))

            status_label = tb.Label(frame, textvariable=status)
            status_label.pack(fill=X)

            dl_state['win'] = win
            dl_state['label'] = label
            dl_state['bar'] = bar
            dl_state['status'] = status

        def update_progress(received: int, total: int | None) -> None:
            label = dl_state.get('label')
            bar = dl_state.get('bar')
            status = dl_state.get('status')
            if label is None or bar is None or status is None:
                return

            mb = received / (1024 * 1024)
            if total and total > 0:
                percent = min(100.0, (received / total) * 100.0)
                bar.configure(mode='determinate', maximum=100, value=percent)
                total_mb = total / (1024 * 1024)
                label.configure(text=f'Downloading update... {mb:.1f} MB / {total_mb:.1f} MB')
                status.set(f'{percent:.0f}%')
            else:
                bar.configure(mode='indeterminate')
                bar.start(12)
                label.configure(text=f'Downloading update... {mb:.1f} MB')
                status.set('Downloading...')

        def set_progress_done() -> None:
            label = dl_state.get('label')
            bar = dl_state.get('bar')
            status = dl_state.get('status')
            if label is None or bar is None or status is None:
                return
            bar.stop()
            bar.configure(mode='determinate', maximum=100, value=100)
            label.configure(text='Download complete. Starting installer...')
            status.set('100%')

        def work() -> None:
            try:
                rel = None
                source_name = 'GitHub release'
                if UPDATE_MANIFEST_URL.strip():
                    try:
                        rel = fetch_latest_manifest(UPDATE_MANIFEST_URL)
                        source_name = 'update manifest'
                    except Exception as manifest_err:
                        _log_exception('manifest update check failed, falling back to GitHub', manifest_err)
                        rel = fetch_latest_release(GITHUB_REPO)
                        source_name = 'GitHub release'
                else:
                    rel = fetch_latest_release(GITHUB_REPO)

                if not is_newer(rel.version, APP_VERSION):
                    self.after(0, lambda: messagebox.showinfo('Update', f'You are up to date. (v{APP_VERSION})'))
                    return

                def prompt_install() -> None:
                    ok = messagebox.askyesno(
                        'Update Available',
                        f'New version available: v{rel.version}\nSource: {source_name}\n\nDownload and install now?',
                    )
                    if not ok:
                        return

                    show_progress('Downloading Update')

                    def dl_work() -> None:
                        try:
                            installer = download_installer(
                                rel.asset_url,
                                progress_cb=lambda rec, tot: self.after(0, lambda: update_progress(rec, tot)),
                            )
                            self.after(0, set_progress_done)
                            run_installer(installer)
                            self.after(
                                0,
                                lambda: messagebox.showinfo(
                                    'Update',
                                    'Installer started. Setup will close and relaunch the app automatically.',
                                ),
                            )
                            self.after(0, close_progress)
                        except Exception as e:
                            _log_exception('update download/install failed', e)
                            self.after(0, close_progress)
                            self.after(0, lambda: messagebox.showerror('Update failed', str(e)))

                    threading.Thread(target=dl_work, daemon=True).start()

                self.after(0, prompt_install)
            except Exception as e:
                _log_exception('update check failed', e)
                self.after(0, lambda: messagebox.showerror('Update failed', str(e)))

        threading.Thread(target=work, daemon=True).start()


class _Tree(tb.Frame):
    def __init__(
        self,
        parent: tb.Frame,
        *,
        columns: tuple[str, ...],
        headings: tuple[str, ...],
        widths: tuple[int, ...],
        height: int = 16,
    ) -> None:
        super().__init__(parent)
        self.tree = tb.Treeview(self, columns=columns, show='headings', height=height)
        for col, head, w in zip(columns, headings, widths, strict=False):
            self.tree.heading(col, text=head)
            self.tree.column(col, width=w)

        vsb = tb.Scrollbar(self, orient='vertical', command=self.tree.yview)
        self.tree.configure(yscrollcommand=vsb.set)

        self.tree.pack(side=LEFT, fill=BOTH, expand=True)
        vsb.pack(side=RIGHT, fill=Y)


class MusicPage(tb.Frame):
    def __init__(self, parent: tb.Frame, app: App) -> None:
        super().__init__(parent)
        self.app = app

        self.items: dict[str, db.MusicAsset] = {}
        self.beat_var = tb.StringVar(value='8')

        tb.Label(self, text='Music', font=('Segoe UI', 16, 'bold')).pack(fill=X, pady=(0, 12))

        actions = tb.Frame(self)
        actions.pack(fill=X, pady=(0, 12))

        tb.Button(actions, text='Import MP3', bootstyle='primary', command=self.on_import).pack(side=LEFT)
        tb.Label(actions, text='Beat drop (s):').pack(side=LEFT, padx=(12, 6))
        tb.Entry(actions, textvariable=self.beat_var, width=10).pack(side=LEFT)
        tb.Button(actions, text='Update Selected', bootstyle='info', command=self.on_update).pack(side=LEFT, padx=8)
        tb.Button(actions, text='Delete Selected', bootstyle='danger', command=self.on_delete).pack(side=RIGHT)

        self.tree_wrap = _Tree(
            self,
            columns=('filename', 'beat'),
            headings=('Filename', 'Beat drop'),
            widths=(700, 120),
            height=18,
        )
        self.tree_wrap.pack(fill=BOTH, expand=True)
        self.tree_wrap.tree.bind('<<TreeviewSelect>>', self.on_select)

        self.refresh()

    def refresh(self) -> None:
        self.items = {m.id: m for m in db.list_music()}
        t = self.tree_wrap.tree
        for item in t.get_children():
            t.delete(item)
        for m in self.items.values():
            t.insert('', END, iid=m.id, values=(m.filename, m.beat_drop_time if m.beat_drop_time is not None else ''))

    def on_select(self, _evt=None) -> None:
        sel = self.tree_wrap.tree.selection()
        if not sel:
            return
        m = self.items.get(sel[0])
        if not m:
            return
        self.beat_var.set('' if m.beat_drop_time is None else str(m.beat_drop_time))

    def on_import(self) -> None:
        fp = filedialog.askopenfilename(
            title='Select audio',
            filetypes=[('Audio', '*.mp3;*.wav;*.m4a'), ('All files', '*.*')],
        )
        if not fp:
            return

        try:
            beat = None
            raw = self.beat_var.get().strip()
            if raw:
                beat = float(raw)

            dest = storage.import_asset(fp, kind='music')
            db.add_music(filename=Path(fp).name, stored_path=str(dest), beat_drop_time=beat)
            self.refresh()
        except Exception as e:
            messagebox.showerror('Import failed', str(e))

    def on_update(self) -> None:
        sel = self.tree_wrap.tree.selection()
        if not sel:
            return

        try:
            beat = None
            raw = self.beat_var.get().strip()
            if raw:
                beat = float(raw)
            db.update_music_beat_drop(sel[0], beat)
            self.refresh()
        except Exception as e:
            messagebox.showerror('Update failed', str(e))

    def on_delete(self) -> None:
        sel = self.tree_wrap.tree.selection()
        if not sel:
            return
        if not messagebox.askyesno('Delete', 'Delete selected music?'):
            return

        for iid in sel:
            m = self.items.get(iid)
            if m:
                storage.delete_file(m.stored_path)
            db.delete_music(iid)

        self.refresh()


class IntrosPage(tb.Frame):
    def __init__(self, parent: tb.Frame, app: App) -> None:
        super().__init__(parent)
        self.app = app
        self.items: dict[str, db.IntroAsset] = {}
        self._selected_intro_id: str | None = None
        self._preview_photo: PhotoImage | None = None
        self._zone_drag_key: str | None = None
        self._zone_drag_last_y: float | None = None
        self._hook_zone_top = 980.0
        self._hook_zone_bottom = 1240.0
        self._edition_zone_top = 1380.0
        self._edition_zone_bottom = 1620.0

        tb.Label(self, text='Intros', font=('Segoe UI', 16, 'bold')).pack(fill=X, pady=(0, 12))

        actions = tb.Frame(self)
        actions.pack(fill=X, pady=(0, 12))

        tb.Button(actions, text='Import MP4', bootstyle='primary', command=self.on_import).pack(side=LEFT)
        tb.Button(actions, text='Save Safe Zones', bootstyle='success', command=self.save_safe_zones).pack(side=LEFT, padx=8)
        tb.Button(actions, text='Delete Selected', bootstyle='danger', command=self.on_delete).pack(side=RIGHT)

        body = tb.Frame(self)
        body.pack(fill=BOTH, expand=True)
        body.columnconfigure(0, weight=1)
        body.columnconfigure(1, weight=0)
        body.rowconfigure(0, weight=1)

        left = tb.Frame(body)
        left.grid(row=0, column=0, sticky='nsew')
        right = tb.Labelframe(body, text='Intro Preview + Safe Zones', padding=8)
        right.grid(row=0, column=1, sticky='ns', padx=(10, 0))

        self.tree_wrap = _Tree(
            left,
            columns=('filename',),
            headings=('Filename',),
            widths=(700,),
            height=18,
        )
        self.tree_wrap.pack(fill=BOTH, expand=True)
        self.tree_wrap.tree.bind('<<TreeviewSelect>>', self.on_select)

        self.preview_canvas = tb.Canvas(right, width=360, height=640, highlightthickness=0)
        self.preview_canvas.pack()
        self.preview_canvas.tag_bind('zone_edge', '<ButtonPress-1>', self._on_zone_drag_start)
        self.preview_canvas.tag_bind('zone_edge', '<B1-Motion>', self._on_zone_drag_motion)
        self.preview_canvas.tag_bind('zone_edge', '<ButtonRelease-1>', self._on_zone_drag_end)
        tb.Label(
            right,
            text='Blue = Hook zone, Green = Edition zone, Red lines = draggable edges',
        ).pack(fill=X, pady=(8, 0))

        self.refresh()
        self._redraw_safe_zone_overlay()

    def _video_to_preview_y(self, y: float) -> float:
        h = self._preview_photo.height() if self._preview_photo is not None else max(1, self.preview_canvas.winfo_height())
        return y * h / VIDEO_H

    def _preview_to_video_y(self, y: float) -> float:
        h = self._preview_photo.height() if self._preview_photo is not None else max(1, self.preview_canvas.winfo_height())
        return max(0.0, min(float(VIDEO_H), y * VIDEO_H / max(1, h)))

    def _zones_summary(self, it: db.IntroAsset) -> str:
        if it.hook_zone_top is None or it.hook_zone_bottom is None or it.edition_zone_top is None or it.edition_zone_bottom is None:
            return 'not set'
        return (
            f'H:{int(it.hook_zone_top)}-{int(it.hook_zone_bottom)} '
            f'E:{int(it.edition_zone_top)}-{int(it.edition_zone_bottom)}'
        )

    def refresh(self) -> None:
        self.items = {i.id: i for i in db.list_intros()}
        t = self.tree_wrap.tree
        for item in t.get_children():
            t.delete(item)
        for it in self.items.values():
            t.insert('', END, iid=it.id, values=(it.filename,))
        if self._selected_intro_id and self._selected_intro_id in self.items:
            t.selection_set(self._selected_intro_id)

    def on_select(self, _evt=None) -> None:
        sel = self.tree_wrap.tree.selection()
        if len(sel) != 1:
            return
        iid = sel[0]
        it = self.items.get(iid)
        if not it:
            return
        self._selected_intro_id = iid
        self._hook_zone_top = float(it.hook_zone_top) if it.hook_zone_top is not None else 980.0
        self._hook_zone_bottom = float(it.hook_zone_bottom) if it.hook_zone_bottom is not None else 1240.0
        self._edition_zone_top = float(it.edition_zone_top) if it.edition_zone_top is not None else 1380.0
        self._edition_zone_bottom = float(it.edition_zone_bottom) if it.edition_zone_bottom is not None else 1620.0
        self._load_intro_preview(it)
        self._redraw_safe_zone_overlay()

    def _load_intro_preview(self, it: db.IntroAsset) -> None:
        try:
            png = render_video_thumbnail(it.stored_path, out_w=360, out_h=640)
            self._preview_photo = PhotoImage(file=Path(png).resolve().as_posix())
        except Exception:
            self._preview_photo = None

    def _redraw_safe_zone_overlay(self) -> None:
        c = self.preview_canvas
        c.delete('all')
        w = self._preview_photo.width() if self._preview_photo is not None else max(1, c.winfo_width())
        h = self._preview_photo.height() if self._preview_photo is not None else max(1, c.winfo_height())
        if self._preview_photo is not None:
            c.create_image(w // 2, h // 2, image=self._preview_photo)
        else:
            c.create_rectangle(0, 0, w, h, fill='#1c2533', outline='')
            c.create_text(w / 2, h / 2, text='Select an intro to preview', fill='#a9b4c2')

        c.create_rectangle(0, 0, 1, 1, fill='#3a7bff', stipple='gray25', outline='red', width=2, tags=('hook_zone_rect',))
        c.create_rectangle(0, 0, 1, 1, fill='#43c46b', stipple='gray25', outline='red', width=2, tags=('edition_zone_rect',))

        c.create_line(0, 0, 1, 0, fill='red', width=3, tags=('zone_edge', 'hook_top', 'hook_top_vis'))
        c.create_line(0, 0, 1, 0, fill='red', width=3, tags=('zone_edge', 'hook_bottom', 'hook_bottom_vis'))
        c.create_line(0, 0, 1, 0, fill='red', width=3, tags=('zone_edge', 'edition_top', 'edition_top_vis'))
        c.create_line(0, 0, 1, 0, fill='red', width=3, tags=('zone_edge', 'edition_bottom', 'edition_bottom_vis'))

        c.create_line(0, 0, 1, 0, fill='#8bd6ff', width=2, dash=(5, 4), tags=('zone_edge', 'hook_mid', 'hook_mid_vis'))
        c.create_line(
            0,
            0,
            1,
            0,
            fill='#8ff0a4',
            width=2,
            dash=(5, 4),
            tags=('zone_edge', 'edition_mid', 'edition_mid_vis'),
        )

        c.create_rectangle(0, 0, 1, 1, fill='', outline='', tags=('zone_edge', 'hook_top', 'hook_top_hit'))
        c.create_rectangle(0, 0, 1, 1, fill='', outline='', tags=('zone_edge', 'hook_bottom', 'hook_bottom_hit'))
        c.create_rectangle(0, 0, 1, 1, fill='', outline='', tags=('zone_edge', 'edition_top', 'edition_top_hit'))
        c.create_rectangle(0, 0, 1, 1, fill='', outline='', tags=('zone_edge', 'edition_bottom', 'edition_bottom_hit'))
        c.create_rectangle(0, 0, 1, 1, fill='', outline='', tags=('zone_edge', 'hook_mid', 'hook_mid_hit'))
        c.create_rectangle(0, 0, 1, 1, fill='', outline='', tags=('zone_edge', 'edition_mid', 'edition_mid_hit'))

        c.create_text(10, 10, text='HOOK SAFE ZONE', fill='white', anchor='nw', font=('Segoe UI', 10, 'bold'), tags=('hook_zone_label',))
        c.create_text(
            10,
            10,
            text='EDITION SAFE ZONE',
            fill='white',
            anchor='nw',
            font=('Segoe UI', 10, 'bold'),
            tags=('edition_zone_label',),
        )

        self._update_zone_overlay_positions()

    def _update_zone_overlay_positions(self) -> None:
        c = self.preview_canvas
        w = self._preview_photo.width() if self._preview_photo is not None else max(1, c.winfo_width())
        hit_half = 10

        hy1 = self._video_to_preview_y(self._hook_zone_top)
        hy2 = self._video_to_preview_y(self._hook_zone_bottom)
        ey1 = self._video_to_preview_y(self._edition_zone_top)
        ey2 = self._video_to_preview_y(self._edition_zone_bottom)
        hmid = (hy1 + hy2) / 2.0
        emid = (ey1 + ey2) / 2.0

        c.coords('hook_zone_rect', 0, hy1, w, hy2)
        c.coords('edition_zone_rect', 0, ey1, w, ey2)

        c.coords('hook_top_vis', 0, hy1, w, hy1)
        c.coords('hook_bottom_vis', 0, hy2, w, hy2)
        c.coords('edition_top_vis', 0, ey1, w, ey1)
        c.coords('edition_bottom_vis', 0, ey2, w, ey2)
        c.coords('hook_mid_vis', 0, hmid, w, hmid)
        c.coords('edition_mid_vis', 0, emid, w, emid)

        c.coords('hook_top_hit', 0, hy1 - hit_half, w, hy1 + hit_half)
        c.coords('hook_bottom_hit', 0, hy2 - hit_half, w, hy2 + hit_half)
        c.coords('edition_top_hit', 0, ey1 - hit_half, w, ey1 + hit_half)
        c.coords('edition_bottom_hit', 0, ey2 - hit_half, w, ey2 + hit_half)
        c.coords('hook_mid_hit', 0, hmid - hit_half, w, hmid + hit_half)
        c.coords('edition_mid_hit', 0, emid - hit_half, w, emid + hit_half)

        c.coords('hook_zone_label', 10, hy1 + 10)
        c.coords('edition_zone_label', 10, ey1 + 10)

    def _on_zone_drag_start(self, event) -> None:
        current = self.preview_canvas.find_withtag('current')
        if not current:
            self._zone_drag_key = None
            self._zone_drag_last_y = None
            return
        tags = set(self.preview_canvas.gettags(current[0]))
        for key in ('hook_top', 'hook_bottom', 'hook_mid', 'edition_top', 'edition_bottom', 'edition_mid'):
            if key in tags:
                self._zone_drag_key = key
                self._zone_drag_last_y = self._preview_to_video_y(event.y)
                return
        self._zone_drag_key = None
        self._zone_drag_last_y = None

    def _on_zone_drag_motion(self, event) -> None:
        if not self._zone_drag_key:
            return
        yv = self._preview_to_video_y(event.y)
        last = self._zone_drag_last_y if self._zone_drag_last_y is not None else yv
        gap = 40.0

        def _shift_zone(top: float, bottom: float, delta: float) -> tuple[float, float]:
            nt = top + delta
            nb = bottom + delta
            if nt < 0.0:
                nb -= nt
                nt = 0.0
            if nb > float(VIDEO_H):
                over = nb - float(VIDEO_H)
                nt -= over
                nb = float(VIDEO_H)
            return nt, nb

        if self._zone_drag_key == 'hook_top':
            self._hook_zone_top = max(0.0, min(self._hook_zone_bottom - gap, yv))
        elif self._zone_drag_key == 'hook_bottom':
            self._hook_zone_bottom = min(float(VIDEO_H), max(self._hook_zone_top + gap, yv))
        elif self._zone_drag_key == 'hook_mid':
            dy = yv - last
            self._hook_zone_top, self._hook_zone_bottom = _shift_zone(self._hook_zone_top, self._hook_zone_bottom, dy)
        elif self._zone_drag_key == 'edition_top':
            self._edition_zone_top = max(0.0, min(self._edition_zone_bottom - gap, yv))
        elif self._zone_drag_key == 'edition_bottom':
            self._edition_zone_bottom = min(float(VIDEO_H), max(self._edition_zone_top + gap, yv))
        elif self._zone_drag_key == 'edition_mid':
            dy = yv - last
            self._edition_zone_top, self._edition_zone_bottom = _shift_zone(
                self._edition_zone_top,
                self._edition_zone_bottom,
                dy,
            )
        self._zone_drag_last_y = yv
        self._update_zone_overlay_positions()

    def _on_zone_drag_end(self, _event=None) -> None:
        self._zone_drag_key = None
        self._zone_drag_last_y = None

    def save_safe_zones(self) -> None:
        if not self._selected_intro_id:
            messagebox.showinfo('Safe zones', 'Select one intro first.')
            return
        try:
            db.update_intro_safe_zones(
                self._selected_intro_id,
                hook_zone_top=self._hook_zone_top,
                hook_zone_bottom=self._hook_zone_bottom,
                edition_zone_top=self._edition_zone_top,
                edition_zone_bottom=self._edition_zone_bottom,
            )
        except Exception as e:
            messagebox.showerror('Save failed', str(e))
            return
        self.refresh()

    def on_import(self) -> None:
        fp = filedialog.askopenfilename(
            title='Select intro video',
            filetypes=[('Video', '*.mp4;*.mov;*.mkv'), ('All files', '*.*')],
        )
        if not fp:
            return

        try:
            dest = storage.import_asset(fp, kind='intros')
            db.add_intro(filename=Path(fp).name, stored_path=str(dest))
            self.refresh()
        except Exception as e:
            messagebox.showerror('Import failed', str(e))

    def on_delete(self) -> None:
        sel = self.tree_wrap.tree.selection()
        if not sel:
            return
        if not messagebox.askyesno('Delete', 'Delete selected intros?'):
            return

        for iid in sel:
            it = self.items.get(iid)
            if it:
                storage.delete_file(it.stored_path)
            db.delete_intro(iid)

        self.refresh()
        self._selected_intro_id = None
        self._preview_photo = None
        self._redraw_safe_zone_overlay()


class ImagesPage(tb.Frame):
    def __init__(self, parent: tb.Frame, app: App) -> None:
        super().__init__(parent)
        self.app = app
        self.items: dict[str, db.ImageAsset] = {}

        self.tags_var = tb.StringVar(value='')

        tb.Label(self, text='Images', font=('Segoe UI', 16, 'bold')).pack(fill=X, pady=(0, 12))

        actions = tb.Frame(self)
        actions.pack(fill=X, pady=(0, 12))

        tb.Button(actions, text='Import Images', bootstyle='primary', command=self.on_import).pack(side=LEFT)
        tb.Label(actions, text='Tags:').pack(side=LEFT, padx=(12, 6))
        tb.Entry(actions, textvariable=self.tags_var, width=42).pack(side=LEFT)
        tb.Button(actions, text='Update Selected', bootstyle='info', command=self.on_update).pack(side=LEFT, padx=8)
        tb.Button(actions, text='Delete Selected', bootstyle='danger', command=self.on_delete).pack(side=RIGHT)

        self.tree_wrap = _Tree(
            self,
            columns=('filename', 'tags'),
            headings=('Filename', 'Tags'),
            widths=(560, 300),
            height=18,
        )
        self.tree_wrap.pack(fill=BOTH, expand=True)
        self.tree_wrap.tree.bind('<<TreeviewSelect>>', self.on_select)

        self.refresh()

    def refresh(self) -> None:
        self.items = {i.id: i for i in db.list_images()}
        t = self.tree_wrap.tree
        for item in t.get_children():
            t.delete(item)
        for it in self.items.values():
            t.insert('', END, iid=it.id, values=(it.filename, it.tags or ''))

    def on_select(self, _evt=None) -> None:
        sel = self.tree_wrap.tree.selection()
        if not sel:
            return
        it = self.items.get(sel[0])
        if not it:
            return
        self.tags_var.set(it.tags or '')

    def on_import(self) -> None:
        fps = filedialog.askopenfilenames(
            title='Select images',
            filetypes=[('Images', '*.jpg;*.jpeg;*.png;*.webp'), ('All files', '*.*')],
        )
        if not fps:
            return

        tags = self.tags_var.get().strip() or None

        try:
            for fp in fps:
                dest = storage.import_asset(fp, kind='images')
                db.add_image(filename=Path(fp).name, stored_path=str(dest), tags=tags)
            self.refresh()
        except Exception as e:
            messagebox.showerror('Import failed', str(e))

    def on_update(self) -> None:
        sel = self.tree_wrap.tree.selection()
        if not sel:
            return

        try:
            tags = self.tags_var.get().strip() or None
            db.update_image_tags(sel[0], tags)
            self.refresh()
        except Exception as e:
            messagebox.showerror('Update failed', str(e))

    def on_delete(self) -> None:
        sel = self.tree_wrap.tree.selection()
        if not sel:
            return
        if not messagebox.askyesno('Delete', 'Delete selected images?'):
            return

        for iid in sel:
            it = self.items.get(iid)
            if it:
                storage.delete_file(it.stored_path)
            db.delete_image(iid)

        self.refresh()


class HookDbPage(tb.Frame):
    def __init__(self, parent: tb.Frame, app: App) -> None:
        super().__init__(parent)
        self.app = app
        self.items: dict[str, db.BatchHook] = {}
        self.hook_size_var = tb.IntVar(value=84)
        self._selected_hook_id: str | None = None
        self._emoji_font = self._resolve_emoji_font(size=11)

        tb.Label(self, text='Databases', font=('Segoe UI', 10, 'bold')).pack(fill=X, pady=(0, 4))
        tb.Label(self, text='Hook DB (Batch only)', font=('Segoe UI', 16, 'bold')).pack(fill=X, pady=(0, 10))
        tb.Label(
            self,
            text='Used only by Batch Generator. Put each line directly in the hook textbox (press Enter for next line).',
        ).pack(fill=X, pady=(0, 10))

        actions = tb.Frame(self)
        actions.pack(fill=X, pady=(0, 12))
        self.hook_input = tb.Text(actions, height=3, width=58, font=self._emoji_font)
        self.hook_input.pack(side=LEFT, fill=X, expand=True)
        btns = tb.Frame(actions)
        btns.pack(side=LEFT, padx=8)
        tb.Button(btns, text='Add Hook', bootstyle='primary', command=self.on_add).pack(fill=X)
        tb.Button(btns, text='Update Selected', bootstyle='info', command=self.on_update_selected).pack(fill=X, pady=6)
        tb.Button(btns, text='Delete Selected', bootstyle='danger', command=self.on_delete).pack(fill=X)

        tune = tb.Frame(self)
        tune.pack(fill=X, pady=(0, 12))
        tb.Label(tune, text='Hook Size').pack(side=LEFT)
        tb.Scale(
            tune,
            from_=36,
            to=160,
            orient='horizontal',
            variable=self.hook_size_var,
            length=200,
            bootstyle='info',
        ).pack(side=LEFT, padx=(8, 6))
        tb.Label(tune, textvariable=self.hook_size_var, width=4).pack(side=LEFT)

        self.tree_wrap = _Tree(
            self,
            columns=('title', 'size'),
            headings=('Hook Title', 'Size'),
            widths=(680, 120),
            height=18,
        )
        self.tree_wrap.pack(fill=BOTH, expand=True)
        self.tree_wrap.tree.bind('<<TreeviewSelect>>', self.on_select)

        self.refresh()

    def _resolve_emoji_font(self, *, size: int) -> tuple[str, int]:
        try:
            families = {name.lower(): name for name in tkfont.families()}
        except Exception:
            families = {}
        for candidate in ('Apple Color Emoji', 'Segoe UI Emoji', 'Noto Color Emoji', 'Twemoji Mozilla', 'Segoe UI'):
            found = families.get(candidate.lower())
            if found:
                return (found, size)
        return ('Segoe UI', size)

    def refresh(self) -> None:
        self.items = {h.id: h for h in db.list_batch_hooks()}
        t = self.tree_wrap.tree
        for item in t.get_children():
            t.delete(item)
        for h in self.items.values():
            size = h.hook_size if h.hook_size is not None else 84
            title_display = (h.title or '').replace('\n', ' ⏎ ')
            t.insert('', END, iid=h.id, values=(title_display, size))
        if self._selected_hook_id and self._selected_hook_id in self.items:
            t.selection_set(self._selected_hook_id)

    def _hook_text_value(self) -> str:
        return self.hook_input.get('1.0', 'end-1c')

    def on_select(self, _evt=None) -> None:
        sel = self.tree_wrap.tree.selection()
        if len(sel) != 1:
            self._selected_hook_id = None
            return
        hid = sel[0]
        h = self.items.get(hid)
        if not h:
            return
        self._selected_hook_id = hid
        self.hook_size_var.set(max(36, min(160, int(h.hook_size if h.hook_size is not None else 84))))
        self.hook_input.delete('1.0', END)
        self.hook_input.insert('1.0', h.title)

    def on_add(self) -> None:
        try:
            db.add_batch_hook(
                title=self._hook_text_value(),
                hook_x=None,
                hook_y=None,
                hook_size=max(36, min(160, int(self.hook_size_var.get() or 84))),
                hook_drop_down=10,
            )
        except Exception as e:
            messagebox.showerror('Add hook failed', str(e))
            return
        self.hook_input.delete('1.0', END)
        self.refresh()

    def on_update_selected(self) -> None:
        if not self._selected_hook_id:
            messagebox.showinfo('Update hook', 'Select one hook to update.')
            return
        try:
            db.update_batch_hook(
                self._selected_hook_id,
                title=self._hook_text_value(),
                hook_size=max(36, min(160, int(self.hook_size_var.get() or 84))),
                hook_drop_down=10,
            )
        except Exception as e:
            messagebox.showerror('Update hook failed', str(e))
            return
        self.refresh()

    def on_delete(self) -> None:
        sel = self.tree_wrap.tree.selection()
        if not sel:
            return
        if not messagebox.askyesno('Delete', 'Delete selected hook(s)?'):
            return
        for hid in sel:
            db.delete_batch_hook(hid)
        self.refresh()


class EditionDbPage(tb.Frame):
    def __init__(self, parent: tb.Frame, app: App) -> None:
        super().__init__(parent)
        self.app = app
        self.items: dict[str, db.BatchEdition] = {}
        self.edition_size_var = tb.IntVar(value=72)
        self._selected_edition_id: str | None = None

        tb.Label(self, text='Databases', font=('Segoe UI', 10, 'bold')).pack(fill=X, pady=(0, 4))
        tb.Label(self, text='Edition DB (Batch only)', font=('Segoe UI', 16, 'bold')).pack(fill=X, pady=(0, 10))
        tb.Label(self, text='Used only by Batch Generator for Edition Source = Database.').pack(fill=X, pady=(0, 10))

        actions = tb.Frame(self)
        actions.pack(fill=X, pady=(0, 12))
        self.edition_input = tb.Text(actions, height=3, width=58)
        self.edition_input.pack(side=LEFT, fill=X, expand=True)
        btns = tb.Frame(actions)
        btns.pack(side=LEFT, padx=8)
        tb.Button(btns, text='Add Edition', bootstyle='primary', command=self.on_add).pack(fill=X)
        tb.Button(btns, text='Update Selected', bootstyle='info', command=self.on_update_selected).pack(fill=X, pady=6)
        tb.Button(btns, text='Delete Selected', bootstyle='danger', command=self.on_delete).pack(fill=X)

        tune = tb.Frame(self)
        tune.pack(fill=X, pady=(0, 12))
        tb.Label(tune, text='Edition Size').pack(side=LEFT)
        tb.Scale(
            tune,
            from_=24,
            to=160,
            orient='horizontal',
            variable=self.edition_size_var,
            length=200,
            bootstyle='info',
        ).pack(side=LEFT, padx=(8, 6))
        tb.Label(tune, textvariable=self.edition_size_var, width=4).pack(side=LEFT)

        self.tree_wrap = _Tree(
            self,
            columns=('title', 'size'),
            headings=('Edition Text', 'Size'),
            widths=(680, 120),
            height=18,
        )
        self.tree_wrap.pack(fill=BOTH, expand=True)
        self.tree_wrap.tree.bind('<<TreeviewSelect>>', self.on_select)

        self.refresh()

    def refresh(self) -> None:
        self.items = {e.id: e for e in db.list_batch_editions()}
        t = self.tree_wrap.tree
        for item in t.get_children():
            t.delete(item)
        for e in self.items.values():
            size = e.edition_size if e.edition_size is not None else 72
            title_display = (e.title or '').replace('\n', ' ⏎ ')
            t.insert('', END, iid=e.id, values=(title_display, size))
        if self._selected_edition_id and self._selected_edition_id in self.items:
            t.selection_set(self._selected_edition_id)

    def _edition_text_value(self) -> str:
        return self.edition_input.get('1.0', 'end-1c')

    def on_select(self, _evt=None) -> None:
        sel = self.tree_wrap.tree.selection()
        if len(sel) != 1:
            self._selected_edition_id = None
            return
        eid = sel[0]
        e = self.items.get(eid)
        if not e:
            return
        self._selected_edition_id = eid
        self.edition_size_var.set(max(24, min(160, int(e.edition_size if e.edition_size is not None else 72))))
        self.edition_input.delete('1.0', END)
        self.edition_input.insert('1.0', e.title)

    def on_add(self) -> None:
        try:
            db.add_batch_edition(
                title=self._edition_text_value(),
                edition_x=None,
                edition_y=None,
                edition_size=max(24, min(160, int(self.edition_size_var.get() or 72))),
                edition_drop_down=10,
            )
        except Exception as e:
            messagebox.showerror('Add edition failed', str(e))
            return
        self.edition_input.delete('1.0', END)
        self.refresh()

    def on_update_selected(self) -> None:
        if not self._selected_edition_id:
            messagebox.showinfo('Update edition', 'Select one edition to update.')
            return
        try:
            db.update_batch_edition(
                self._selected_edition_id,
                title=self._edition_text_value(),
                edition_size=max(24, min(160, int(self.edition_size_var.get() or 72))),
                edition_drop_down=10,
            )
        except Exception as e:
            messagebox.showerror('Update edition failed', str(e))
            return
        self.refresh()

    def on_delete(self) -> None:
        sel = self.tree_wrap.tree.selection()
        if not sel:
            return
        if not messagebox.askyesno('Delete', 'Delete selected edition(s)?'):
            return
        for eid in sel:
            db.delete_batch_edition(eid)
        self.refresh()


class CreatePage(tb.Frame):
    def __init__(self, parent: tb.Frame, app: App) -> None:
        super().__init__(parent)
        self.app = app

        self.category_var = tb.StringVar(value='Random')
        self.music_var = tb.StringVar(value='Random')
        self.intro_var = tb.StringVar(value='Random')

        self.hook_size_var = tb.StringVar(value='84')
        self.edition_size_var = tb.StringVar(value='72')
        self.stroke_var = tb.StringVar(value='8')

        self.image_count_var = tb.StringVar(value='3')
        self.ordered_image_paths: list[str] = []
        self._ordered_drag_iid: str | None = None

        self._preview_photo: PhotoImage | None = None

        self.music_map: dict[str, str] = {}
        self.intro_map: dict[str, str] = {}
        self.intro_path_map: dict[str, str] = {}
        self._intro_thumb_photo: PhotoImage | None = None
        self._intro_thumb_token = 0

        tb.Label(self, text='Create Video', font=('Segoe UI', 16, 'bold')).pack(fill=X, pady=(0, 12))

        body = tb.Frame(self)
        body.pack(fill=BOTH, expand=True)

        body.columnconfigure(0, weight=1)
        body.columnconfigure(1, weight=0)
        body.rowconfigure(0, weight=1)

        left = tb.Frame(body)
        left.grid(row=0, column=0, sticky='nsew')
        left.columnconfigure(0, weight=1)
        left.rowconfigure(0, weight=1)

        right = tb.Frame(body, width=420)
        right.grid(row=0, column=1, sticky='ns', padx=(12, 0))
        right.grid_propagate(False)

        scroll = tb.Frame(left)
        scroll.grid(row=0, column=0, sticky='nsew')

        self._form_canvas = tb.Canvas(scroll, highlightthickness=0)
        self._form_vsb = tb.Scrollbar(scroll, orient='vertical', command=self._form_canvas.yview)
        self._form_canvas.configure(yscrollcommand=self._form_vsb.set)

        self._form_canvas.pack(side=LEFT, fill=BOTH, expand=True)
        self._form_vsb.pack(side=RIGHT, fill=Y)

        form = tb.Frame(self._form_canvas)
        self._form_window = self._form_canvas.create_window((0, 0), window=form, anchor='nw')

        def _sync_scroll(_evt=None) -> None:
            try:
                self._form_canvas.configure(scrollregion=self._form_canvas.bbox('all'))
            except Exception:
                pass

        def _sync_width(evt) -> None:
            try:
                self._form_canvas.itemconfigure(self._form_window, width=evt.width)
            except Exception:
                pass

        form.bind('<Configure>', _sync_scroll)
        self._form_canvas.bind('<Configure>', _sync_width)

        def _on_mousewheel(evt) -> str:
            try:
                self._form_canvas.yview_scroll(int(-1 * (evt.delta / 120)), 'units')
            except Exception:
                pass
            return 'break'

        self._form_canvas.bind('<MouseWheel>', _on_mousewheel)
        form.bind('<MouseWheel>', _on_mousewheel)

        def row(label: str, widget: tb.Widget) -> tb.Frame:
            r = tb.Frame(form)
            r.pack(fill=X, pady=6)
            tb.Label(r, text=label, width=18).pack(side=LEFT)
            widget.pack(side=LEFT, fill=X, expand=True)
            return r

        ordered_wrap = tb.Frame(form)
        self.ordered_tree = tb.Treeview(
            ordered_wrap,
            columns=('idx', 'file'),
            show='headings',
            height=6,
            selectmode='extended',
        )
        self.ordered_tree.heading('idx', text='#')
        self.ordered_tree.heading('file', text='File')
        self.ordered_tree.column('idx', width=40, stretch=False, anchor='center')
        self.ordered_tree.column('file', width=280, stretch=True)

        self.ordered_tree.bind('<ButtonPress-1>', self._on_ordered_drag_start, add=True)
        self.ordered_tree.bind('<ButtonRelease-1>', self._on_ordered_drag_end, add=True)

        ordered_vsb = tb.Scrollbar(ordered_wrap, orient='vertical', command=self.ordered_tree.yview)
        self.ordered_tree.configure(yscrollcommand=ordered_vsb.set)

        ordered_btns = tb.Frame(ordered_wrap)
        tb.Button(ordered_btns, text='Add...', bootstyle='secondary', command=self.add_ordered_images).pack(
            fill=X, pady=2
        )
        tb.Button(ordered_btns, text='Remove', bootstyle='danger', command=self.remove_ordered_images).pack(
            fill=X, pady=2
        )
        tb.Button(ordered_btns, text='Up', bootstyle='secondary', command=self.move_ordered_image_up).pack(
            fill=X, pady=2
        )
        tb.Button(ordered_btns, text='Down', bootstyle='secondary', command=self.move_ordered_image_down).pack(
            fill=X, pady=2
        )
        tb.Button(ordered_btns, text='Clear', bootstyle='warning', command=self.clear_ordered_images).pack(
            fill=X, pady=2
        )

        self.ordered_tree.pack(side=LEFT, fill=BOTH, expand=True)
        ordered_vsb.pack(side=LEFT, fill=Y)
        ordered_btns.pack(side=LEFT, fill=Y, padx=8)
        row('Ordered Images', ordered_wrap)

        selectors = tb.Frame(form)
        selectors.pack(fill=X, pady=6)
        selectors.columnconfigure(1, weight=1)
        selectors.columnconfigure(3, weight=1)
        selectors.columnconfigure(5, weight=1)

        tb.Label(selectors, text='Category').grid(row=0, column=0, sticky='w')
        self.category_combo = tb.Combobox(selectors, textvariable=self.category_var, values=['Random'])
        self.category_combo.grid(row=0, column=1, sticky='ew', padx=(6, 12))

        tb.Label(selectors, text='Music').grid(row=0, column=2, sticky='w')
        self.music_combo = tb.Combobox(selectors, textvariable=self.music_var, values=['Random'])
        self.music_combo.grid(row=0, column=3, sticky='ew', padx=(6, 12))

        tb.Label(selectors, text='Intro').grid(row=0, column=4, sticky='w')
        intro_cell = tb.Frame(selectors)
        intro_cell.grid(row=0, column=5, sticky='ew', padx=(6, 0))
        intro_cell.columnconfigure(0, weight=1)
        self.intro_combo = tb.Combobox(intro_cell, textvariable=self.intro_var, values=['Random'])
        self.intro_combo.grid(row=0, column=0, sticky='ew')
        self.intro_thumb_label = tb.Label(intro_cell, text='No\\nPreview', anchor='center', width=8)
        self.intro_thumb_label.grid(row=0, column=1, padx=(8, 0), sticky='e')
        self.intro_combo.bind('<<ComboboxSelected>>', lambda _e: self.update_intro_thumbnail())

        self.hook_text = tb.Text(form, height=3, width=32)
        self.hook_text.insert('1.0', 'Wallpapers You Will\nDie For')
        row('Hook Text', self.hook_text)

        self.edition_text = tb.Text(form, height=2, width=32)
        row('Edition Text', self.edition_text)

        sizes = tb.Frame(form)
        sizes.pack(fill=X, pady=6)
        sizes.columnconfigure(1, weight=1)
        sizes.columnconfigure(3, weight=1)
        sizes.columnconfigure(5, weight=1)

        tb.Label(sizes, text='Hook Size').grid(row=0, column=0, sticky='w')
        tb.Entry(sizes, textvariable=self.hook_size_var, width=8).grid(row=0, column=1, sticky='w', padx=(6, 12))
        tb.Label(sizes, text='Edition Size').grid(row=0, column=2, sticky='w')
        tb.Entry(sizes, textvariable=self.edition_size_var, width=8).grid(row=0, column=3, sticky='w', padx=(6, 12))
        tb.Label(sizes, text='Stroke').grid(row=0, column=4, sticky='w')
        tb.Entry(sizes, textvariable=self.stroke_var, width=8).grid(row=0, column=5, sticky='w', padx=(6, 0))

        tb.Label(sizes, text='Images').grid(row=1, column=0, sticky='w', pady=(8, 0))
        tb.Combobox(
            sizes,
            textvariable=self.image_count_var,
            values=[str(i) for i in range(3, 16)],
            width=6,
            state='readonly',
        ).grid(row=1, column=1, sticky='w', padx=(6, 0), pady=(8, 0))

        actions = tb.Frame(left)
        actions.grid(row=1, column=0, sticky='ew', pady=14)

        self.preview_btn = tb.Button(actions, text='Preview', bootstyle='info', command=self.on_preview)
        self.preview_btn.pack(side=LEFT)
        self.generate_btn = tb.Button(actions, text='Generate', bootstyle='success', command=self.on_generate)
        self.generate_btn.pack(side=LEFT, padx=8)
        tb.Button(actions, text='Open Output Folder', bootstyle='secondary', command=self.open_output_folder).pack(
            side=LEFT, padx=10
        )
        tb.Button(actions, text='Open Video', bootstyle='secondary', command=self.open_video).pack(side=LEFT)
        tb.Button(actions, text='Export...', bootstyle='primary', command=self.export_video).pack(side=LEFT, padx=10)

        self.status_var = tb.StringVar(value='Ready')
        tb.Label(left, textvariable=self.status_var).grid(row=2, column=0, sticky='ew')

        self.preview_wrap = tb.Frame(right)
        self.preview_wrap.pack(fill=BOTH, expand=True)
        tb.Label(self.preview_wrap, text='Preview', font=('Segoe UI', 12, 'bold')).pack(anchor='w')
        self.preview_img_label = tb.Label(
            self.preview_wrap,
            text='Click Preview to render the first frame.',
            anchor='center',
        )
        self.preview_img_label.pack(fill=BOTH, expand=True)

        self.refresh()
        self.refresh_ordered_images_view()
        self.update_intro_thumbnail()

    def refresh(self) -> None:
        cats = ['Random'] + db.distinct_categories()
        self.category_combo.configure(values=cats)
        if self.category_var.get() not in cats:
            self.category_var.set(cats[0] if cats else 'Random')

        self.music_map = {}
        music_vals = ['Random']
        for m in db.list_music():
            label = f"{m.filename} ({m.id[:8]})"
            self.music_map[label] = m.id
            music_vals.append(label)
        self.music_combo.configure(values=music_vals)
        if self.music_var.get() not in music_vals:
            self.music_var.set('Random')

        self.intro_map = {}
        self.intro_path_map = {}
        intro_vals = ['Random']
        for it in db.list_intros():
            label = f"{it.filename} ({it.id[:8]})"
            self.intro_map[label] = it.id
            self.intro_path_map[label] = it.stored_path
            intro_vals.append(label)
        self.intro_combo.configure(values=intro_vals)
        if self.intro_var.get() not in intro_vals:
            self.intro_var.set('Random')
        self.update_intro_thumbnail()

    def update_intro_thumbnail(self) -> None:
        sel = self.intro_var.get()
        intro_path = self.intro_path_map.get(sel)
        if not intro_path:
            self._intro_thumb_photo = None
            self.intro_thumb_label.configure(image='', text='No\\nPreview')
            return

        self._intro_thumb_token += 1
        token = self._intro_thumb_token
        self.intro_thumb_label.configure(text='Loading...', image='')

        def work() -> None:
            try:
                png = render_video_thumbnail(intro_path, out_w=56, out_h=96)

                def update() -> None:
                    if token != self._intro_thumb_token:
                        return
                    photo = PhotoImage(file=Path(png).resolve().as_posix())
                    self._intro_thumb_photo = photo
                    self.intro_thumb_label.configure(image=photo, text='')

                self.after(0, update)
            except Exception:
                def fail() -> None:
                    if token != self._intro_thumb_token:
                        return
                    self._intro_thumb_photo = None
                    self.intro_thumb_label.configure(image='', text='No\\nPreview')

                self.after(0, fail)

        threading.Thread(target=work, daemon=True).start()

    def refresh_ordered_images_view(self) -> None:
        try:
            t = self.ordered_tree
        except Exception:
            return

        for item in t.get_children():
            t.delete(item)

        for i, p in enumerate(self.ordered_image_paths, start=1):
            try:
                name = Path(p).name
            except Exception:
                name = str(p)
            t.insert('', END, iid=str(i - 1), values=(i, name))

    def _on_ordered_drag_start(self, evt) -> None:
        try:
            iid = self.ordered_tree.identify_row(evt.y)
        except Exception:
            iid = ''
        self._ordered_drag_iid = iid or None

    def _on_ordered_drag_end(self, evt) -> None:
        src_iid = self._ordered_drag_iid
        self._ordered_drag_iid = None
        if not src_iid:
            return

        try:
            dst_iid = self.ordered_tree.identify_row(evt.y)
        except Exception:
            return
        if not dst_iid or dst_iid == src_iid:
            return

        try:
            src = int(src_iid)
            dst = int(dst_iid)
        except Exception:
            return
        if not (0 <= src < len(self.ordered_image_paths)):
            return

        item = self.ordered_image_paths.pop(src)
        if dst > src:
            dst -= 1
        dst = max(0, min(dst, len(self.ordered_image_paths)))
        self.ordered_image_paths.insert(dst, item)
        self.refresh_ordered_images_view()
        try:
            self.ordered_tree.selection_set(str(dst))
        except Exception:
            pass

    def add_ordered_images(self) -> None:
        initialdir = None
        try:
            initialdir = str(paths.images_dir())
        except Exception:
            initialdir = None

        fps = filedialog.askopenfilenames(
            title='Add images',
            initialdir=initialdir,
            filetypes=[('Images', '*.jpg;*.jpeg;*.png;*.webp'), ('All files', '*.*')],
        )
        if not fps:
            return

        for fp in fps:
            if fp not in self.ordered_image_paths:
                self.ordered_image_paths.append(fp)

        if len(self.ordered_image_paths) > 15:
            self.ordered_image_paths = self.ordered_image_paths[:15]
            messagebox.showinfo('Images', 'Maximum 15 images. Extra images were ignored.')

        self.refresh_ordered_images_view()

    def remove_ordered_images(self) -> None:
        sel = getattr(self, 'ordered_tree', None).selection() if hasattr(self, 'ordered_tree') else ()
        if not sel:
            return

        idxs: list[int] = []
        for s in sel:
            try:
                idxs.append(int(s))
            except Exception:
                continue

        for idx in sorted(set(idxs), reverse=True):
            if 0 <= idx < len(self.ordered_image_paths):
                self.ordered_image_paths.pop(idx)

        self.refresh_ordered_images_view()

    def move_ordered_image_up(self) -> None:
        sel = getattr(self, 'ordered_tree', None).selection() if hasattr(self, 'ordered_tree') else ()
        if len(sel) != 1:
            return
        try:
            idx = int(sel[0])
        except Exception:
            return
        if idx <= 0 or idx >= len(self.ordered_image_paths):
            return
        self.ordered_image_paths[idx - 1], self.ordered_image_paths[idx] = (
            self.ordered_image_paths[idx],
            self.ordered_image_paths[idx - 1],
        )
        self.refresh_ordered_images_view()
        try:
            self.ordered_tree.selection_set(str(idx - 1))
        except Exception:
            pass

    def move_ordered_image_down(self) -> None:
        sel = getattr(self, 'ordered_tree', None).selection() if hasattr(self, 'ordered_tree') else ()
        if len(sel) != 1:
            return
        try:
            idx = int(sel[0])
        except Exception:
            return
        if idx < 0 or idx >= len(self.ordered_image_paths) - 1:
            return
        self.ordered_image_paths[idx + 1], self.ordered_image_paths[idx] = (
            self.ordered_image_paths[idx],
            self.ordered_image_paths[idx + 1],
        )
        self.refresh_ordered_images_view()
        try:
            self.ordered_tree.selection_set(str(idx + 1))
        except Exception:
            pass

    def clear_ordered_images(self) -> None:
        self.ordered_image_paths = []
        self.refresh_ordered_images_view()

    def on_preview(self) -> None:
        try:
            self.preview_btn.configure(state='disabled')
        except Exception:
            pass
        self.status_var.set('Rendering preview...')

        def work() -> None:
            try:
                hook = self.hook_text.get('1.0', 'end-1c')
                edition = self.edition_text.get('1.0', 'end-1c')

                opts = GenerateOptions(
                    category='random',
                    intro_id=self._selected_intro_id(),
                    intro_path=None,
                    hook_text=hook,
                    edition_text=edition,
                    hook_font_size=int(self.hook_size_var.get() or '84'),
                    edition_font_size=int(self.edition_size_var.get() or '72'),
                    stroke_width=int(self.stroke_var.get() or '8'),
                )

                png = render_intro_preview(opts)

                def update() -> None:
                    try:
                        if not Path(png).exists():
                            raise FileNotFoundError(str(png))
                        photo = PhotoImage(file=Path(png).resolve().as_posix())
                        self._preview_photo = photo
                        self.preview_img_label.configure(image=photo, text='')
                        self.preview_img_label.image = photo
                        self.status_var.set('Preview ready')
                    except Exception as e:
                        messagebox.showerror('Preview failed', str(e))
                        self.status_var.set('Preview failed')

                self.after(0, update)
            except Exception as e:
                _log_exception('preview failed', e)
                self.after(0, lambda: messagebox.showerror('Preview failed', str(e)))
                self.after(0, lambda: self.status_var.set('Preview failed'))
            finally:
                self.after(0, lambda: self.preview_btn.configure(state='normal'))

        threading.Thread(target=work, daemon=True).start()

    def _selected_music_id(self) -> str:
        sel = self.music_var.get()
        if sel == 'Random':
            return 'random'
        return self.music_map.get(sel, 'random')

    def _selected_intro_id(self) -> str:
        sel = self.intro_var.get()
        if sel == 'Random':
            return 'random'
        return self.intro_map.get(sel, 'random')

    def on_generate(self) -> None:
        self.generate_btn.configure(state='disabled')
        self.status_var.set('Generating...')

        def work() -> None:
            try:
                hook = self.hook_text.get('1.0', 'end-1c')
                edition = self.edition_text.get('1.0', 'end-1c')

                ordered_paths = list(self.ordered_image_paths)
                if ordered_paths:
                    image_paths = ordered_paths[:15]
                else:
                    image_paths = None

                if image_paths is not None and len(image_paths) < 3:
                    raise ValueError('Please select at least 3 images.')

                if image_paths is not None:
                    image_count = len(image_paths)
                else:
                    image_count = int(self.image_count_var.get() or '3')

                cat = (self.category_var.get() or '').strip()
                if not cat or cat.lower() == 'random':
                    cat = 'random'

                opts = GenerateOptions(
                    category=cat,
                    music_id=self._selected_music_id(),
                    intro_id=self._selected_intro_id(),
                    image_paths=image_paths,
                    hook_text=hook,
                    edition_text=edition,
                    hook_font_size=int(self.hook_size_var.get() or '84'),
                    edition_font_size=int(self.edition_size_var.get() or '72'),
                    stroke_width=int(self.stroke_var.get() or '8'),
                    image_count=image_count,
                )

                out = generate_video(opts)
                self.app.current_output = out
                self.after(0, lambda: self.status_var.set(f'Done: {out}'))
            except Exception as e:
                self.after(0, lambda: messagebox.showerror('Generate failed', str(e)))
                self.after(0, lambda: self.status_var.set('Failed'))
            finally:
                self.after(0, lambda: self.generate_btn.configure(state='normal'))

        threading.Thread(target=work, daemon=True).start()

    def open_output_folder(self) -> None:
        try:
            os.startfile(str(paths.generated_dir()))
        except Exception as e:
            messagebox.showerror('Open folder failed', str(e))

    def open_video(self) -> None:
        if not self.app.current_output or not Path(self.app.current_output).exists():
            messagebox.showinfo('Open Video', 'Generate a video first.')
            return
        try:
            os.startfile(str(self.app.current_output))
        except Exception as e:
            messagebox.showerror('Open video failed', str(e))

    def export_video(self) -> None:
        if not self.app.current_output or not Path(self.app.current_output).exists():
            messagebox.showinfo('Export', 'Generate a video first.')
            return

        initial = settings.get_last_export_dir()
        dest_dir = filedialog.askdirectory(title='Export to folder', initialdir=str(initial))
        if not dest_dir:
            return

        dest_dir_p = Path(dest_dir)
        try:
            dest_dir_p.mkdir(parents=True, exist_ok=True)
            settings.set_last_export_dir(dest_dir_p)

            src = Path(self.app.current_output)
            dest = dest_dir_p / src.name
            shutil.copyfile(str(src), str(dest))
            messagebox.showinfo('Export', f'Exported to:\n{dest}')
        except Exception as e:
            messagebox.showerror('Export failed', str(e))


class BatchCreatePage(tb.Frame):
    def __init__(self, parent: tb.Frame, app: App) -> None:
        super().__init__(parent)
        self.app = app

        self._preview_photo: PhotoImage | None = None

        self.folder_var = tb.StringVar(value='')
        self.images_per_video_var = tb.StringVar(value='3')
        self.video_count_var = tb.StringVar(value='1')
        self.shuffle_var = tb.BooleanVar(value=True)

        self.music_var = tb.StringVar(value='Random')
        self.intro_var = tb.StringVar(value='Random')
        self.intro_source_var = tb.StringVar(value='database')
        self.intro_folder_var = tb.StringVar(value='')
        self.font_path_var = tb.StringVar(value='')
        self.progress_var = tb.DoubleVar(value=0.0)
        self.progress_text_var = tb.StringVar(value='Progress: 0/0')

        self.hook_size_var = tb.StringVar(value='84')
        self.edition_size_var = tb.StringVar(value='72')
        self.stroke_var = tb.StringVar(value='8')
        self.emoji_path_var = tb.StringVar(value='')
        self.emoji_size_var = tb.IntVar(value=96)
        self.hook_source_var = tb.StringVar(value='custom')
        self.placement_mode_var = tb.StringVar(value='safe_zones')
        self.edition_mode_var = tb.StringVar(value='custom')
        self.edition_start_var = tb.StringVar(value='61')
        self.next_edition_var = tb.StringVar(value='')

        self._hook_x_pos: float | None = None
        self._hook_y_pos: float | None = None
        self._edition_x_pos: float | None = None
        self._edition_y_pos: float | None = None
        self._emoji_x_pos: float | None = None
        self._emoji_y_pos: float | None = None
        self._preview_emoji_photo: PhotoImage | None = None
        self._preview_drag_item: int | None = None
        self._preview_drag_last: tuple[int, int] | None = None
        self._preview_after_id: str | None = None
        self._preview_rendering = False
        self._preview_dirty = False
        self._show_preview_movers = True
        self._preview_hook_text = ''
        self._preview_edition_text = ''
        self._random_hook_cycle_ids: deque[str] = deque()
        self._random_hook_last_id: str | None = None
        self._random_edition_cycle_ids: deque[str] = deque()
        self._random_edition_last_id: str | None = None
        self._hook_fit_cache: dict[tuple[str, int], int] = {}

        self.music_map: dict[str, str] = {}
        self.intro_map: dict[str, str] = {}
        self.intro_asset_map: dict[str, db.IntroAsset] = {}
        self.batch_hook_map: dict[str, db.BatchHook] = {}
        self.batch_edition_map: dict[str, db.BatchEdition] = {}

        tb.Label(self, text='Batch Generator', font=('Segoe UI', 16, 'bold')).pack(fill=X, pady=(0, 12))

        scroll = tb.Frame(self)
        scroll.pack(fill=BOTH, expand=True)

        self._batch_canvas = tb.Canvas(scroll, highlightthickness=0)
        self._batch_vsb = tb.Scrollbar(scroll, orient='vertical', command=self._batch_canvas.yview)
        self._batch_canvas.configure(yscrollcommand=self._batch_vsb.set)

        self._batch_canvas.pack(side=LEFT, fill=BOTH, expand=True)
        self._batch_vsb.pack(side=RIGHT, fill=Y)

        body = tb.Frame(self._batch_canvas)
        self._batch_window = self._batch_canvas.create_window((0, 0), window=body, anchor='nw')
        self._batch_body = body

        self._batch_canvas.bind('<Configure>', self._on_batch_canvas_configure)
        body.bind('<Configure>', self._on_batch_body_configure)
        self._batch_canvas.bind(
            '<MouseWheel>', lambda e: self._batch_canvas.yview_scroll(int(-1 * (e.delta / 120)), 'units')
        )

        form = tb.Frame(body)
        form.pack(fill=X)
        form.columnconfigure(1, weight=1)

        form_row = 0

        def row(parent: tb.Frame, label: str, widget: tb.Widget, *, pady: int = 6) -> tb.Frame:
            nonlocal form_row
            tb.Label(parent, text=label, width=16, anchor='w').grid(
                row=form_row,
                column=0,
                sticky='w',
                padx=(0, 8),
                pady=pady,
            )
            widget.grid(row=form_row, column=1, sticky='ew', pady=pady)
            form_row += 1
            return parent

        folder_row = tb.Frame(form)
        self.folder_entry = tb.Entry(folder_row, textvariable=self.folder_var)
        self.folder_entry.pack(side=LEFT, fill=X, expand=True)
        tb.Button(folder_row, text='Browse...', bootstyle='secondary', command=self.pick_folder).pack(side=LEFT, padx=6)
        row(form, 'Images Folder', folder_row)

        self._bind_folder_drop(self.folder_entry)

        images_row = tb.Frame(form)
        tb.Combobox(
            images_row,
            textvariable=self.images_per_video_var,
            values=[str(i) for i in range(3, 16)],
            width=8,
            state='readonly',
        ).pack(side=LEFT, anchor='w')
        row(form, 'Images / Video', images_row)

        videos_row = tb.Frame(form)
        tb.Entry(videos_row, textvariable=self.video_count_var, width=10).pack(side=LEFT, anchor='w')
        row(form, 'Videos to Make', videos_row)

        shuffle_row = tb.Frame(form)
        tb.Checkbutton(shuffle_row, text='Enabled', variable=self.shuffle_var, bootstyle='round-toggle').pack(side=LEFT, anchor='w')
        row(form, 'Shuffle Images', shuffle_row)

        intro_source_row = tb.Frame(form)
        tb.Radiobutton(
            intro_source_row,
            text='Database',
            value='database',
            variable=self.intro_source_var,
            bootstyle='info-toolbutton',
        ).pack(side=LEFT)
        tb.Radiobutton(
            intro_source_row,
            text='Custom Folder',
            value='custom_folder',
            variable=self.intro_source_var,
            bootstyle='info-toolbutton',
        ).pack(side=LEFT, padx=(8, 0))
        row(form, 'Intro Source', intro_source_row)

        placement_row = tb.Frame(form)
        tb.Radiobutton(
            placement_row,
            text='Use Intro Safe Zones',
            value='safe_zones',
            variable=self.placement_mode_var,
            bootstyle='info-toolbutton',
        ).pack(side=LEFT)
        tb.Radiobutton(
            placement_row,
            text='Custom Movers',
            value='custom',
            variable=self.placement_mode_var,
            bootstyle='info-toolbutton',
        ).pack(side=LEFT, padx=(8, 0))
        row(form, 'Placement', placement_row)

        selectors = tb.Frame(form)
        selectors.columnconfigure(1, weight=1)
        selectors.columnconfigure(3, weight=1)

        tb.Label(selectors, text='Music').grid(row=0, column=0, sticky='w')
        self.music_combo = tb.Combobox(selectors, textvariable=self.music_var, values=['Random'])
        self.music_combo.grid(row=0, column=1, sticky='ew', padx=(6, 12))

        tb.Label(selectors, text='Intro').grid(row=0, column=2, sticky='w')
        self.intro_combo = tb.Combobox(selectors, textvariable=self.intro_var, values=['Random'])
        self.intro_combo.grid(row=0, column=3, sticky='ew', padx=(6, 0))

        row(form, 'Music / Intro', selectors)

        intro_folder_row = tb.Frame(form)
        self.intro_folder_entry = tb.Entry(intro_folder_row, textvariable=self.intro_folder_var)
        self.intro_folder_entry.pack(side=LEFT, fill=X, expand=True)
        self.pick_intro_folder_btn = tb.Button(
            intro_folder_row,
            text='Browse...',
            bootstyle='secondary',
            command=self.pick_intro_folder,
        )
        self.pick_intro_folder_btn.pack(side=LEFT, padx=6)
        self.clear_intro_folder_btn = tb.Button(
            intro_folder_row,
            text='Clear',
            bootstyle='warning',
            command=self.clear_intro_folder,
        )
        self.clear_intro_folder_btn.pack(side=LEFT)
        row(form, 'Intro Folder', intro_folder_row)

        font_row = tb.Frame(form)
        tb.Entry(font_row, textvariable=self.font_path_var).pack(side=LEFT, fill=X, expand=True)
        tb.Button(font_row, text='Pick...', bootstyle='secondary', command=self.pick_font).pack(side=LEFT, padx=6)
        tb.Button(font_row, text='Clear', bootstyle='warning', command=self.clear_font).pack(side=LEFT)
        row(form, 'Font', font_row)

        self.hook_text = tb.Text(form, height=3, width=40)
        self.hook_text.insert('1.0', 'Wallpapers You Will\nDie For')
        row(form, 'Hook Text', self.hook_text)

        hook_source_row = tb.Frame(form)
        tb.Radiobutton(
            hook_source_row,
            text='Custom',
            value='custom',
            variable=self.hook_source_var,
            bootstyle='info-toolbutton',
        ).pack(side=LEFT)
        tb.Radiobutton(
            hook_source_row,
            text='Random (DB)',
            value='random_db',
            variable=self.hook_source_var,
            bootstyle='info-toolbutton',
        ).pack(side=LEFT, padx=(8, 0))
        row(form, 'Hook Source', hook_source_row)

        self.edition_text = tb.Text(form, height=2, width=40)
        row(form, 'Edition Text', self.edition_text)

        edition_mode_row = tb.Frame(form)
        tb.Radiobutton(
            edition_mode_row,
            text='Custom (same for all)',
            value='custom',
            variable=self.edition_mode_var,
            bootstyle='info-toolbutton',
        ).pack(side=LEFT)
        tb.Radiobutton(
            edition_mode_row,
            text='Count Up',
            value='countup',
            variable=self.edition_mode_var,
            bootstyle='info-toolbutton',
        ).pack(side=LEFT, padx=(8, 8))
        tb.Radiobutton(
            edition_mode_row,
            text='Database',
            value='db',
            variable=self.edition_mode_var,
            bootstyle='info-toolbutton',
        ).pack(side=LEFT, padx=(0, 10))
        tb.Label(edition_mode_row, text='Start #').pack(side=LEFT)
        self.edition_start_entry = tb.Entry(edition_mode_row, textvariable=self.edition_start_var, width=8)
        self.edition_start_entry.pack(side=LEFT, padx=(6, 0))
        row(form, 'Edition Source', edition_mode_row)

        self.folder_info_var = tb.StringVar(value='No folder selected.')
        tb.Label(body, textvariable=self.folder_info_var).pack(fill=X, pady=(6, 0))

        tb.Label(body, textvariable=self.next_edition_var).pack(fill=X, pady=(6, 0))

        sizes = tb.Frame(form)
        tb.Label(sizes, text='Hook Size').pack(side=LEFT)
        tb.Entry(sizes, textvariable=self.hook_size_var, width=8).pack(side=LEFT)
        tb.Label(sizes, text='Edition Size').pack(side=LEFT, padx=(12, 6))
        tb.Entry(sizes, textvariable=self.edition_size_var, width=8).pack(side=LEFT)
        tb.Label(sizes, text='Stroke').pack(side=LEFT, padx=(12, 6))
        tb.Entry(sizes, textvariable=self.stroke_var, width=8).pack(side=LEFT)
        row(form, 'Text Style', sizes)

        emoji_row = tb.Frame(form)
        self.emoji_entry = tb.Entry(emoji_row, textvariable=self.emoji_path_var)
        self.emoji_entry.pack(side=LEFT, fill=X, expand=True)
        self.emoji_entry.bind('<Control-v>', self._on_emoji_paste_shortcut)
        self.emoji_entry.bind('<Control-V>', self._on_emoji_paste_shortcut)
        tb.Button(emoji_row, text='Pick...', bootstyle='secondary', command=self.pick_emoji).pack(side=LEFT, padx=6)
        tb.Button(emoji_row, text='Paste', bootstyle='info', command=self.paste_emoji).pack(side=LEFT, padx=(0, 6))
        tb.Button(emoji_row, text='Clear', bootstyle='warning', command=self.clear_emoji).pack(side=LEFT)
        row(form, 'Emoji Image', emoji_row)

        emoji_size_row = tb.Frame(form)
        tb.Scale(
            emoji_size_row,
            from_=48,
            to=180,
            orient='horizontal',
            variable=self.emoji_size_var,
            length=220,
            bootstyle='info',
        ).pack(side=LEFT)
        tb.Label(emoji_size_row, textvariable=self.emoji_size_var, width=4).pack(side=LEFT, padx=(8, 0))
        row(form, 'Emoji Size', emoji_size_row)

        row(form, '', tb.Label(form, text='Drag Hook / Edition / Emoji on preview to position.'))

        self.preview_frame = tb.Labelframe(body, text='Preview', padding=8)
        self.preview_frame.pack(fill=X, pady=(10, 0))
        self.preview_canvas = tb.Canvas(self.preview_frame, width=360, height=640, highlightthickness=0)
        self.preview_canvas.pack(anchor='w')
        self.preview_canvas.create_text(180, 320, text='No preview yet', fill='#a9b4c2')
        self.preview_canvas.tag_bind('draggable', '<ButtonPress-1>', self._on_preview_drag_start)
        self.preview_canvas.tag_bind('draggable', '<B1-Motion>', self._on_preview_drag_motion)

        actions = tb.Frame(body)
        actions.pack(fill=X, pady=14)
        self.preview_btn = tb.Button(actions, text='Preview', bootstyle='info', command=self.on_preview)
        self.preview_btn.pack(side=LEFT)
        tb.Button(actions, text='Align Emoji to Hook End', bootstyle='secondary', command=self.align_emoji_to_hook_end).pack(
            side=LEFT, padx=(8, 0)
        )
        self.toggle_movers_text = tb.StringVar(value='Hide Movers')
        tb.Button(actions, textvariable=self.toggle_movers_text, bootstyle='secondary', command=self.toggle_preview_movers).pack(
            side=LEFT, padx=(8, 0)
        )
        self.generate_btn = tb.Button(actions, text='Generate Batch', bootstyle='success', command=self.on_generate)
        self.generate_btn.pack(side=LEFT, padx=(8, 0))
        tb.Button(actions, text='Open Output Folder', bootstyle='secondary', command=self.open_output_folder).pack(
            side=LEFT, padx=10
        )

        self.status_var = tb.StringVar(value='Ready')
        tb.Label(body, textvariable=self.status_var).pack(fill=X, pady=(6, 0))
        tb.Progressbar(body, variable=self.progress_var, maximum=100, bootstyle='info').pack(fill=X, pady=(6, 0))
        tb.Label(body, textvariable=self.progress_text_var).pack(fill=X, pady=(4, 0))

        self.folder_var.trace_add('write', lambda *_: self._refresh_folder_summary())
        self.images_per_video_var.trace_add('write', lambda *_: self._refresh_folder_summary())
        self.hook_source_var.trace_add('write', lambda *_: self._update_hook_source_ui())
        self.placement_mode_var.trace_add('write', lambda *_: self._queue_live_preview())
        self.edition_mode_var.trace_add('write', lambda *_: self._update_edition_mode_ui())
        self.edition_start_var.trace_add('write', lambda *_: self._refresh_next_edition_preview())
        self.intro_source_var.trace_add('write', lambda *_: self._update_intro_source_ui())

        self.font_path_var.trace_add('write', lambda *_: self._queue_live_preview())
        self.hook_size_var.trace_add('write', lambda *_: self._queue_live_preview())
        self.edition_size_var.trace_add('write', lambda *_: self._queue_live_preview())
        self.stroke_var.trace_add('write', lambda *_: self._queue_live_preview())
        self.emoji_path_var.trace_add('write', lambda *_: self._queue_live_preview())
        self.emoji_size_var.trace_add('write', lambda *_: self._queue_live_preview())
        self.edition_mode_var.trace_add('write', lambda *_: self._queue_live_preview())
        self.edition_start_var.trace_add('write', lambda *_: self._queue_live_preview())
        self.hook_source_var.trace_add('write', lambda *_: self._queue_live_preview())
        self.intro_source_var.trace_add('write', lambda *_: self._queue_live_preview())
        self.intro_var.trace_add('write', lambda *_: self._queue_live_preview())
        self.intro_folder_var.trace_add('write', lambda *_: self._queue_live_preview())

        def _on_edition_modified(_evt=None) -> None:
            try:
                if self.edition_text.edit_modified():
                    self.edition_text.edit_modified(False)
                    self._refresh_next_edition_preview()
                    self._queue_live_preview()
            except Exception:
                pass

        def _on_hook_modified(_evt=None) -> None:
            try:
                if self.hook_text.edit_modified():
                    self.hook_text.edit_modified(False)
                    self._queue_live_preview()
            except Exception:
                pass

        self.edition_text.bind('<<Modified>>', _on_edition_modified)
        self.hook_text.bind('<<Modified>>', _on_hook_modified)

        self.refresh()
        self._update_hook_source_ui()
        self._update_edition_mode_ui()
        self._update_intro_source_ui()
        self._refresh_next_edition_preview()

    def _update_hook_source_ui(self) -> None:
        mode = (self.hook_source_var.get() or 'custom').strip().lower()
        state = 'normal' if mode == 'custom' else 'disabled'
        try:
            self.hook_text.configure(state=state)
        except Exception:
            pass

    def _refresh_batch_hooks_library(self) -> None:
        hooks = db.list_batch_hooks()
        self.batch_hook_map = {h.id: h for h in hooks}
        available = {h.id for h in hooks if (h.title or '').strip()}
        self._random_hook_cycle_ids = deque([hid for hid in self._random_hook_cycle_ids if hid in available])
        if self._random_hook_last_id not in available:
            self._random_hook_last_id = None

    def _refresh_batch_editions_library(self) -> None:
        editions = db.list_batch_editions()
        self.batch_edition_map = {e.id: e for e in editions}
        available = {e.id for e in editions if (e.title or '').strip()}
        self._random_edition_cycle_ids = deque([eid for eid in self._random_edition_cycle_ids if eid in available])
        if self._random_edition_last_id not in available:
            self._random_edition_last_id = None

    def _next_random_hook_profile(self, hooks: list[db.BatchHook]) -> db.BatchHook:
        if not hooks:
            raise ValueError('No saved hooks found. Add hooks in Hook Library or switch Hook Source to Custom.')

        hook_ids = [h.id for h in hooks]
        hook_map = {h.id: h for h in hooks}

        if not self._random_hook_cycle_ids:
            order = hook_ids[:]
            random.shuffle(order)
            if self._random_hook_last_id and len(order) > 1 and order[0] == self._random_hook_last_id:
                order.append(order.pop(0))
            self._random_hook_cycle_ids = deque(order)

        while self._random_hook_cycle_ids:
            hid = self._random_hook_cycle_ids.popleft()
            hook = hook_map.get(hid)
            if hook is not None:
                self._random_hook_last_id = hid
                return hook

        self._random_hook_cycle_ids = deque()
        return self._next_random_hook_profile(hooks)

    def _current_hook_profile(self, *, consume_random: bool = True) -> db.BatchHook | None:
        mode = (self.hook_source_var.get() or 'custom').strip().lower()
        if mode == 'custom':
            return None

        hooks = [h for h in self.batch_hook_map.values() if (h.title or '').strip()]
        if not hooks:
            hooks = [h for h in db.list_batch_hooks() if (h.title or '').strip()]
        if not hooks:
            raise ValueError('No saved hooks found. Add hooks in Hook Library or switch Hook Source to Custom.')
        if not consume_random:
            return random.choice(hooks)
        return self._next_random_hook_profile(hooks)

    def _next_random_edition_profile(self, editions: list[db.BatchEdition]) -> db.BatchEdition:
        if not editions:
            raise ValueError('No saved editions found. Add editions in Edition Library or switch Edition Source.')

        edition_ids = [e.id for e in editions]
        edition_map = {e.id: e for e in editions}

        if not self._random_edition_cycle_ids:
            order = edition_ids[:]
            random.shuffle(order)
            if self._random_edition_last_id and len(order) > 1 and order[0] == self._random_edition_last_id:
                order.append(order.pop(0))
            self._random_edition_cycle_ids = deque(order)

        while self._random_edition_cycle_ids:
            eid = self._random_edition_cycle_ids.popleft()
            edition = edition_map.get(eid)
            if edition is not None:
                self._random_edition_last_id = eid
                return edition

        self._random_edition_cycle_ids = deque()
        return self._next_random_edition_profile(editions)

    def _current_edition_profile(self, *, consume_random: bool = True) -> db.BatchEdition | None:
        mode = (self.edition_mode_var.get() or 'custom').strip().lower()
        if mode != 'db':
            return None

        editions = [e for e in self.batch_edition_map.values() if (e.title or '').strip()]
        if not editions:
            editions = [e for e in db.list_batch_editions() if (e.title or '').strip()]
        if not editions:
            raise ValueError('No saved editions found. Add editions in Edition Library or switch Edition Source.')
        if not consume_random:
            return random.choice(editions)
        return self._next_random_edition_profile(editions)

    def _current_edition_text(self, *, index: int, consume_random: bool) -> str:
        try:
            base = self.edition_text.get('1.0', 'end-1c')
        except Exception:
            base = ''
        mode = (self.edition_mode_var.get() or 'custom').strip().lower()
        if mode == 'countup':
            raw_start = (self.edition_start_var.get() or '').strip()
            try:
                start_number = int(raw_start)
            except Exception:
                raise ValueError('Edition Start # must be a whole number.')
            part = start_number + index
            base_clean = (base or '').strip()
            return f'{base_clean} {part}'.strip() if base_clean else str(part)
        if mode == 'db':
            edition = self._current_edition_profile(consume_random=consume_random)
            if edition is None:
                raise ValueError('Edition Source is Database but no edition could be resolved.')
            return edition.title
        return base

    def _update_intro_source_ui(self) -> None:
        mode = (self.intro_source_var.get() or 'database').strip().lower()
        use_custom = mode == 'custom_folder'
        try:
            self.intro_combo.configure(state='disabled' if use_custom else 'readonly')
        except Exception:
            pass
        try:
            state = 'normal' if use_custom else 'disabled'
            self.intro_folder_entry.configure(state=state)
            self.pick_intro_folder_btn.configure(state=state)
            self.clear_intro_folder_btn.configure(state=state)
        except Exception:
            pass

    def _on_batch_canvas_configure(self, event) -> None:
        try:
            self._batch_canvas.itemconfigure(self._batch_window, width=event.width)
        except Exception:
            pass

    def _on_batch_body_configure(self, _event=None) -> None:
        try:
            self._batch_canvas.configure(scrollregion=self._batch_canvas.bbox('all'))
        except Exception:
            pass

    def _scroll_to_preview(self) -> None:
        try:
            self.update_idletasks()
            body_h = max(1, self._batch_body.winfo_height())
            y = max(0, self.preview_frame.winfo_y() - 8)
            self._batch_canvas.yview_moveto(min(1.0, y / body_h))
        except Exception:
            pass

    def _queue_live_preview(self, delay_ms: int = 350) -> None:
        try:
            if self._preview_after_id is not None:
                self.after_cancel(self._preview_after_id)
        except Exception:
            pass
        self._preview_after_id = self.after(delay_ms, self._run_live_preview)

    def _run_live_preview(self) -> None:
        self._preview_after_id = None
        try:
            if not self.winfo_ismapped():
                return
            if str(self.generate_btn.cget('state')) == 'disabled':
                return
        except Exception:
            pass
        self.on_preview(show_errors=False, auto_scroll=False)

    def _bind_folder_drop(self, widget: tb.Widget) -> None:
        try:
            widget.drop_target_register('DND_Files')
            widget.dnd_bind('<<Drop>>', self._on_folder_drop)
        except Exception:
            # tkdnd may not be available in all environments; browse still works.
            pass

    def _on_folder_drop(self, event) -> None:
        raw = (getattr(event, 'data', '') or '').strip()
        if not raw:
            return
        if raw.startswith('{') and raw.endswith('}'):
            raw = raw[1:-1]
        p = Path(raw)
        if p.is_dir():
            self.folder_var.set(str(p))

    def pick_folder(self) -> None:
        initial = settings.get_last_export_dir()
        folder = filedialog.askdirectory(title='Select images folder', initialdir=str(initial))
        if not folder:
            return
        self.folder_var.set(folder)

    def pick_intro_folder(self) -> None:
        initial = settings.get_last_export_dir()
        folder = filedialog.askdirectory(title='Select intro videos folder', initialdir=str(initial))
        if not folder:
            return
        self.intro_folder_var.set(folder)

    def clear_intro_folder(self) -> None:
        self.intro_folder_var.set('')

    def pick_font(self) -> None:
        initialdir = None
        try:
            win_dir = Path(os.environ.get('WINDIR', r'C:\\Windows'))
            fonts_dir = win_dir / 'Fonts'
            if fonts_dir.exists() and fonts_dir.is_dir():
                initialdir = str(fonts_dir)
        except Exception:
            initialdir = None

        fp = filedialog.askopenfilename(
            title='Select font',
            initialdir=initialdir,
            filetypes=[('Fonts', '*.ttf *.otf'), ('All files', '*.*')],
        )
        if not fp:
            return
        self.font_path_var.set(fp)

    def clear_font(self) -> None:
        self.font_path_var.set('')

    def pick_emoji(self) -> None:
        fp = filedialog.askopenfilename(
            title='Select emoji image',
            filetypes=[('Images', '*.png *.jpg *.jpeg *.webp'), ('All files', '*.*')],
        )
        if not fp:
            return
        self.emoji_path_var.set(fp)

    def _clipboard_image_path(self) -> str | None:
        allowed_exts = {'.png', '.jpg', '.jpeg', '.webp'}
        try:
            raw = (self.clipboard_get() or '').strip()
        except Exception:
            return None
        if not raw:
            return None

        candidates: list[str] = []
        try:
            candidates = [str(v).strip() for v in self.tk.splitlist(raw) if str(v).strip()]
        except Exception:
            candidates = [raw]

        for item in candidates:
            s = item.strip().strip('"')
            if s.startswith('{') and s.endswith('}'):
                s = s[1:-1].strip()
            lower_s = s.lower()
            if lower_s.startswith('file:///'):
                s = s[8:]
                if os.name == 'nt':
                    s = s.replace('/', '\\')
            p = Path(s)
            if p.exists() and p.is_file() and p.suffix.lower() in allowed_exts:
                return str(p)
        return None

    def paste_emoji(self, *, show_errors: bool = True) -> bool:
        p = self._clipboard_image_path()
        if not p:
            if show_errors:
                messagebox.showerror(
                    'Paste failed',
                    'No image file found in clipboard. Copy an image file in Explorer and click Paste, or use Pick...',
                )
            return False
        self.emoji_path_var.set(p)
        return True

    def _on_emoji_paste_shortcut(self, _event=None):
        if self.paste_emoji(show_errors=False):
            return 'break'
        return None

    def clear_emoji(self) -> None:
        self.emoji_path_var.set('')
        self._preview_emoji_photo = None
        self._emoji_x_pos = None
        self._emoji_y_pos = None

    def _intro_files_in_folder(self) -> list[Path]:
        folder = (self.intro_folder_var.get() or '').strip()
        if not folder:
            return []
        p = Path(folder)
        if not p.exists() or not p.is_dir():
            return []
        exts = {'.mp4', '.mov', '.mkv', '.webm', '.avi'}
        return sorted([f for f in p.iterdir() if f.is_file() and f.suffix.lower() in exts], key=lambda f: f.name.lower())

    def refresh(self) -> None:
        music_items = db.list_music()
        music_names = ['Random'] + [m.filename for m in music_items]
        self.music_map = {m.filename: m.id for m in music_items}
        self.music_combo.configure(values=music_names)
        if self.music_var.get() not in music_names:
            self.music_var.set('Random')

        intro_items = db.list_intros()
        intro_names = ['Random'] + [i.filename for i in intro_items]
        self.intro_map = {i.filename: i.id for i in intro_items}
        self.intro_asset_map = {i.id: i for i in intro_items}
        self.intro_combo.configure(values=intro_names)
        if self.intro_var.get() not in intro_names:
            self.intro_var.set('Random')

        self._refresh_batch_hooks_library()
        self._refresh_batch_editions_library()

        self._refresh_folder_summary()
        self._refresh_next_edition_preview()

    def _estimate_line_width(self, text: str, font_size: int) -> float:
        units = 0.0
        for ch in text:
            if ch.isspace():
                units += 0.42
                continue
            o = ord(ch)
            if 0x1F300 <= o <= 0x1FAFF or 0x2600 <= o <= 0x27BF:
                units += 1.25
            elif ch in 'ilI.,\'`!|:;':
                units += 0.38
            elif ch.isupper():
                units += 0.90
            else:
                units += 0.76
        return units * float(font_size)

    def _fit_hook_font_size(self, hook_text: str, desired_size: int, *, min_size: int = 16, side_margin: int = 16) -> int:
        cache_key = (hook_text, desired_size)
        cached = self._hook_fit_cache.get(cache_key)
        if cached is not None:
            return cached
        lines = [ln for ln in (hook_text or '').replace('\r\n', '\n').replace('\r', '\n').split('\n') if ln.strip()]
        if not lines:
            out = max(min_size, desired_size)
            self._hook_fit_cache[cache_key] = out
            return out
        max_width = float(max(120, VIDEO_W - (2 * side_margin) - 4))
        size = max(min_size, desired_size)
        while size > min_size:
            widest = max(self._estimate_line_width(ln, size) for ln in lines)
            if widest <= max_width:
                break
            size -= 1
        out = max(min_size, size)
        self._hook_fit_cache[cache_key] = out
        return out

    def _current_hook_payload(self, *, consume_random: bool = True) -> tuple[str, int, int]:
        hook_size_default = max(36, min(180, int(self.hook_size_var.get() or '84')))
        hook = self._current_hook_profile(consume_random=consume_random)
        if hook is None:
            hook_text = self.hook_text.get('1.0', 'end-1c')
            return hook_text, self._fit_hook_font_size(hook_text, hook_size_default), 10

        hook_text = hook.title
        desired_size = max(36, min(180, int(hook.hook_size if hook.hook_size is not None else hook_size_default)))
        fitted_size = self._fit_hook_font_size(hook_text, desired_size)
        return (hook_text, fitted_size, max(0, min(120, int(hook.hook_drop_down if hook.hook_drop_down is not None else 10))))

    def _safe_zone_positions_for_intro(
        self,
        intro_id: str | None,
        *,
        hook_text: str,
        hook_size: int,
        hook_drop_down: int,
        edition_text: str,
        edition_size: int,
    ) -> tuple[float | None, float | None]:
        if not intro_id:
            return None, None
        it = self.intro_asset_map.get(intro_id)
        if not it:
            return None, None

        if (
            it.hook_zone_top is None
            or it.hook_zone_bottom is None
            or it.edition_zone_top is None
            or it.edition_zone_bottom is None
        ):
            return None, None

        def _line_count(text: str) -> int:
            raw = (text or '').replace('\r\n', '\n').replace('\r', '\n')
            lines = [ln for ln in raw.split('\n') if ln.strip()]
            return max(1, len(lines))

        hook_lines = _line_count(hook_text)
        edition_lines = _line_count(edition_text)
        hook_block_h = (hook_lines * hook_size) + (max(0, hook_lines - 1) * max(0, hook_drop_down))
        edition_block_h = (edition_lines * edition_size) + (max(0, edition_lines - 1) * 10)

        # Hook must never spill downward out of its safe zone.
        hook_y = float(it.hook_zone_bottom) - float(hook_block_h)
        # Edition must spill downward if oversized (never upward).
        edition_y = float(it.edition_zone_top)

        return hook_y, edition_y

    def _image_files_in_folder(self) -> list[Path]:
        folder = (self.folder_var.get() or '').strip()
        if not folder:
            return []
        p = Path(folder)
        if not p.exists() or not p.is_dir():
            return []
        exts = {'.jpg', '.jpeg', '.png', '.webp'}
        return sorted([f for f in p.iterdir() if f.is_file() and f.suffix.lower() in exts], key=lambda f: f.name.lower())

    def _refresh_folder_summary(self) -> None:
        files = self._image_files_in_folder()
        if not files:
            self.folder_info_var.set('No valid image folder selected.')
            return
        try:
            per_video = max(3, min(15, int(self.images_per_video_var.get() or '3')))
        except Exception:
            per_video = 3
        possible = len(files) // per_video
        self.folder_info_var.set(
            f'Found {len(files)} images. With {per_video} per video, you can make up to {possible} videos.'
        )

    def _update_edition_mode_ui(self) -> None:
        mode = (self.edition_mode_var.get() or '').strip().lower()
        state = 'normal' if mode == 'countup' else 'disabled'
        try:
            self.edition_start_entry.configure(state=state)
        except Exception:
            pass

        try:
            self.edition_text.configure(state='disabled' if mode == 'db' else 'normal')
        except Exception:
            pass

        self._refresh_next_edition_preview()

    def _refresh_next_edition_preview(self) -> None:
        try:
            edition_for_video = self._current_edition_text(index=0, consume_random=False)
            self.next_edition_var.set(f'Next edition text: {edition_for_video}')
        except Exception:
            self.next_edition_var.set('Next edition text: (invalid configuration)')

    def _selected_music_id(self) -> str:
        sel = self.music_var.get()
        if sel == 'Random':
            return 'random'
        return self.music_map.get(sel, 'random')

    def _selected_intro_id(self) -> str:
        sel = self.intro_var.get()
        if sel == 'Random':
            return 'random'
        return self.intro_map.get(sel, 'random')

    def _format_eta(self, seconds: float) -> str:
        sec = max(0, int(round(seconds)))
        mins, rem = divmod(sec, 60)
        return f'{mins:02d}:{rem:02d}'

    def _video_to_preview_xy(self, x: float | None, y: float | None) -> tuple[float | None, float | None]:
        if x is None or y is None:
            return None, None
        w = self._preview_photo.width() if self._preview_photo is not None else max(1, self.preview_canvas.winfo_width())
        h = self._preview_photo.height() if self._preview_photo is not None else max(1, self.preview_canvas.winfo_height())
        sx = w / 1080.0
        sy = h / 1920.0
        return x * sx, y * sy

    def _preview_to_video_xy(self, x: float, y: float) -> tuple[float, float]:
        w = self._preview_photo.width() if self._preview_photo is not None else max(1, self.preview_canvas.winfo_width())
        h = self._preview_photo.height() if self._preview_photo is not None else max(1, self.preview_canvas.winfo_height())
        sx = w / 1080.0
        sy = h / 1920.0
        sx = sx if sx > 0 else (1.0 / 3.0)
        sy = sy if sy > 0 else (1.0 / 3.0)
        return x / sx, y / sy

    def _default_preview_positions(self) -> dict[str, tuple[float, float]]:
        if self._preview_photo is not None:
            w = max(1, self._preview_photo.width())
            h = max(1, self._preview_photo.height())
        else:
            w = max(1, self.preview_canvas.winfo_width())
            h = max(1, self.preview_canvas.winfo_height())
        return {
            'hook': (w / 2.0, h * 0.62),
            'edition': (w / 2.0, h * 0.78),
            'emoji': (w / 2.0, h * 0.88),
        }

    def _redraw_preview_canvas(self, *, auto_scroll: bool = False) -> None:
        if self._preview_photo is None:
            return
        photo = self._preview_photo
        self.preview_canvas.delete('all')
        self.preview_canvas.configure(width=photo.width(), height=photo.height())
        self.preview_canvas.create_image(0, 0, image=photo, anchor='nw')
        if self._show_preview_movers:
            self._draw_preview_overlay(self._preview_hook_text, self._preview_edition_text)
        if auto_scroll:
            self._scroll_to_preview()

    def toggle_preview_movers(self) -> None:
        self._show_preview_movers = not self._show_preview_movers
        self.toggle_movers_text.set('Hide Movers' if self._show_preview_movers else 'Show Movers')
        self._redraw_preview_canvas(auto_scroll=False)

    def align_emoji_to_hook_end(self) -> None:
        hook_items = self.preview_canvas.find_withtag('hook_item')
        px = py = None
        if hook_items:
            try:
                bbox = self.preview_canvas.bbox(hook_items[0])
                if bbox:
                    px = float(bbox[2] + 10)
                    py = float((bbox[1] + bbox[3]) / 2.0)
            except Exception:
                px = py = None

        if px is None or py is None:
            try:
                left, top, right, bottom = self._estimate_hook_bbox_preview()
                px = right + 10.0
                py = (top + bottom) / 2.0
            except Exception:
                defaults = self._default_preview_positions()
                hx, hy = defaults['hook']
                px = hx + 90
                py = hy

        w = self._preview_photo.width() if self._preview_photo is not None else max(1, self.preview_canvas.winfo_width())
        h = self._preview_photo.height() if self._preview_photo is not None else max(1, self.preview_canvas.winfo_height())
        px = max(8.0, min(float(w - 8), px))
        py = max(8.0, min(float(h - 8), py))

        vx, vy = self._preview_to_video_xy(px, py)
        self._emoji_x_pos, self._emoji_y_pos = vx, vy
        self._redraw_preview_canvas(auto_scroll=False)
        self._queue_live_preview(delay_ms=80)

    def _estimate_hook_bbox_preview(self) -> tuple[float, float, float, float]:
        if self._preview_photo is not None:
            w = max(1, self._preview_photo.width())
            h = max(1, self._preview_photo.height())
        else:
            w = max(1, self.preview_canvas.winfo_width())
            h = max(1, self.preview_canvas.winfo_height())

        raw = (self._preview_hook_text or '').replace('\r\n', '\n').replace('\r', '\n')
        lines = [ln.strip() for ln in raw.split('\n') if ln.strip()]
        if not lines:
            lines = ['Hook']

        try:
            hook_size = int(self.hook_size_var.get() or '84')
        except Exception:
            hook_size = 84
        sy = h / 1920.0
        font_px = max(8, int(round(hook_size * sy)))
        spacing_px = max(2, int(round(10 * sy)))
        font = tkfont.Font(family='Segoe UI', size=font_px, weight='bold')

        max_w = float(max(font.measure(line) for line in lines))
        block_h = float((len(lines) * font_px) + (max(0, len(lines) - 1) * spacing_px))
        cx = w / 2.0

        _, y = self._video_to_preview_xy(None, self._hook_y_pos)
        top = y if y is not None else ((h * 0.62) - block_h)
        left = cx - (max_w / 2.0)
        right = cx + (max_w / 2.0)
        bottom = top + block_h
        return left, top, right, bottom

    def _draw_preview_overlay(self, hook_text: str, edition_text: str) -> None:
        defaults = self._default_preview_positions()

        if self._preview_photo is not None:
            h = max(1, self._preview_photo.height())
        else:
            h = max(1, self.preview_canvas.winfo_height())

        sy = h / 1920.0
        line_spacing_px = max(2, int(round(10 * sy)))

        try:
            hook_size = int(self.hook_size_var.get() or '84')
        except Exception:
            hook_size = 84
        try:
            edition_size = int(self.edition_size_var.get() or '72')
        except Exception:
            edition_size = 72

        hook_font_px = max(8, int(round(hook_size * sy)))
        edition_font_px = max(8, int(round(edition_size * sy)))

        hook_raw = (hook_text or '').replace('\r\n', '\n').replace('\r', '\n')
        edition_raw = (edition_text or '').replace('\r\n', '\n').replace('\r', '\n')
        hook_lines = [ln.strip() for ln in hook_raw.split('\n') if ln.strip()]
        edition_lines = [ln.strip() for ln in edition_raw.split('\n') if ln.strip()]
        if not hook_lines:
            hook_lines = ['Hook']
        if not edition_lines:
            edition_lines = ['Edition']

        hook_block_h = (len(hook_lines) * hook_font_px) + (max(0, len(hook_lines) - 1) * line_spacing_px)
        edition_block_h = (len(edition_lines) * edition_font_px) + (max(0, len(edition_lines) - 1) * line_spacing_px)

        hook_default_x, hook_default_y = defaults['hook']
        edition_default_x, edition_default_y = defaults['edition']
        _, hy = self._video_to_preview_xy(None, self._hook_y_pos)
        _, ey = self._video_to_preview_xy(None, self._edition_y_pos)
        hx = hook_default_x
        ex = edition_default_x
        if hy is None:
            hy = hook_default_y - hook_block_h
        if ey is None:
            ey = edition_default_y - edition_block_h

        self.preview_canvas.create_text(
            hx,
            hy,
            text='\n'.join(hook_lines),
            fill='#ffe58f',
            font=('Segoe UI', hook_font_px, 'bold'),
            justify='center',
            anchor='n',
            tags=('draggable', 'hook_item'),
        )
        self.preview_canvas.create_text(
            ex,
            ey,
            text='\n'.join(edition_lines),
            fill='#b7f0ff',
            font=('Segoe UI', edition_font_px, 'bold'),
            justify='center',
            anchor='n',
            tags=('draggable', 'edition_item'),
        )

        emoji_path = (self.emoji_path_var.get() or '').strip()
        if emoji_path and Path(emoji_path).exists():
            try:
                px, py = self._video_to_preview_xy(self._emoji_x_pos, self._emoji_y_pos)
                if px is None or py is None:
                    px, py = defaults['emoji']

                handle_r = 6
                self.preview_canvas.create_oval(
                    px - handle_r,
                    py - handle_r,
                    px + handle_r,
                    py + handle_r,
                    fill='#f7e8a3',
                    outline='',
                    stipple='gray75',
                    tags=('draggable', 'emoji_item'),
                )
                self.preview_canvas.create_text(
                    px,
                    py,
                    text='✕',
                    fill='#333333',
                    font=('Segoe UI', 9, 'bold'),
                    tags=('draggable', 'emoji_item', 'emoji_handle'),
                )
            except Exception:
                self._preview_emoji_photo = None

    def _on_preview_drag_start(self, event) -> None:
        item = self.preview_canvas.find_withtag('current')
        if not item:
            return
        self._preview_drag_item = item[0]
        self._preview_drag_last = (event.x, event.y)

    def _on_preview_drag_motion(self, event) -> None:
        if self._preview_drag_item is None or self._preview_drag_last is None:
            return
        x0, y0 = self.preview_canvas.coords(self._preview_drag_item)[:2]

        tags = set(self.preview_canvas.gettags(self._preview_drag_item))
        placement_mode = (self.placement_mode_var.get() or 'custom').strip().lower()
        if placement_mode == 'safe_zones' and ('hook_item' in tags or 'edition_item' in tags):
            return
        if 'hook_item' in tags or 'edition_item' in tags:
            self.preview_canvas.coords(self._preview_drag_item, x0, event.y)
        elif 'emoji_item' in tags:
            last_x, last_y = self._preview_drag_last
            dx = event.x - last_x
            dy = event.y - last_y
            self.preview_canvas.move('emoji_item', dx, dy)
        else:
            self.preview_canvas.coords(self._preview_drag_item, event.x, event.y)
        self._preview_drag_last = (event.x, event.y)

        if 'emoji_item' in tags:
            handle = self.preview_canvas.find_withtag('emoji_handle')
            if not handle:
                return
            x, y = self.preview_canvas.coords(handle[0])[:2]
        else:
            x, y = self.preview_canvas.coords(self._preview_drag_item)[:2]
        vx, vy = self._preview_to_video_xy(x, y)
        if 'hook_item' in tags:
            self._hook_y_pos = vy
        elif 'edition_item' in tags:
            self._edition_y_pos = vy
        elif 'emoji_item' in tags:
            self._emoji_x_pos, self._emoji_y_pos = vx, vy

    def on_preview(self, *, show_errors: bool = True, auto_scroll: bool = True) -> None:
        if self._preview_rendering:
            self._preview_dirty = True
            return
        self._preview_rendering = True
        self._preview_dirty = False
        try:
            self.preview_btn.configure(state='disabled')
        except Exception:
            pass
        self.status_var.set('Rendering preview...')

        def work() -> None:
            try:
                hook, hook_size, hook_drop_down = self._current_hook_payload(consume_random=False)
                edition_for_preview = self._current_edition_text(index=0, consume_random=False)
                font_path = (self.font_path_var.get() or '').strip() or None
                if font_path:
                    fp = Path(font_path)
                    if not fp.exists() or not fp.is_file():
                        raise ValueError('Selected font file not found. Pick a valid .ttf/.otf or clear Font.')

                emoji_path = (self.emoji_path_var.get() or '').strip() or None
                if emoji_path and (not Path(emoji_path).exists() or not Path(emoji_path).is_file()):
                    raise ValueError('Selected emoji image not found. Pick a valid image file or clear Emoji Image.')

                intro_id: str | None = None
                intro_path: str | None = None
                safe_intro_id: str | None = None
                intro_mode = (self.intro_source_var.get() or 'database').strip().lower()
                placement_mode = (self.placement_mode_var.get() or 'custom').strip().lower()
                if intro_mode == 'custom_folder':
                    if placement_mode == 'safe_zones':
                        raise ValueError('Use Intro Safe Zones requires Intro Source = Database.')
                    intro_files = self._intro_files_in_folder()
                    if not intro_files:
                        raise ValueError('Custom Intro Folder has no valid videos. Add .mp4/.mov/.mkv/.webm/.avi files.')
                    intro_path = str(random.choice(intro_files))
                else:
                    picked_intro = self._selected_intro_id()
                    if placement_mode == 'safe_zones':
                        if picked_intro == 'random':
                            if not self.intro_asset_map:
                                raise ValueError('No intros found in database for safe zones.')
                            it = random.choice(list(self.intro_asset_map.values()))
                        else:
                            it = self.intro_asset_map.get(picked_intro)
                            if it is None:
                                raise ValueError('Selected intro was not found in database.')
                        intro_path = it.stored_path
                        safe_intro_id = it.id
                    else:
                        intro_id = picked_intro
                        if picked_intro != 'random':
                            safe_intro_id = picked_intro

                hook_y = self._hook_y_pos
                edition_y = self._edition_y_pos
                if placement_mode == 'safe_zones':
                    hook_y, edition_y = self._safe_zone_positions_for_intro(
                        safe_intro_id,
                        hook_text=hook,
                        hook_size=hook_size,
                        hook_drop_down=hook_drop_down,
                        edition_text=edition_for_preview,
                        edition_size=int(self.edition_size_var.get() or '72'),
                    )
                    if hook_y is None or edition_y is None:
                        raise ValueError('Selected intro has no safe zones. Set zones in Intros page first.')

                opts = GenerateOptions(
                    category='random',
                    intro_id=intro_id,
                    intro_path=intro_path,
                    font_path=font_path,
                    hook_text=hook,
                    edition_text=edition_for_preview,
                    hook_font_size=hook_size,
                    edition_font_size=int(self.edition_size_var.get() or '72'),
                    stroke_width=int(self.stroke_var.get() or '8'),
                    hook_x=None,
                    hook_y=hook_y,
                    hook_line_spacing=hook_drop_down,
                    edition_x=None,
                    edition_y=edition_y,
                    emoji_path=emoji_path,
                    emoji_size=max(24, min(220, int(self.emoji_size_var.get() or 96))),
                    emoji_x=self._emoji_x_pos,
                    emoji_y=self._emoji_y_pos,
                )

                png = render_intro_preview(opts)

                def update() -> None:
                    try:
                        if not Path(png).exists():
                            raise FileNotFoundError(str(png))
                        photo = PhotoImage(file=Path(png).resolve().as_posix())
                        self._preview_photo = photo
                        self._hook_y_pos = hook_y
                        self._edition_y_pos = edition_y
                        self._preview_hook_text = hook
                        self._preview_edition_text = edition_for_preview
                        self._redraw_preview_canvas(auto_scroll=auto_scroll)
                        self.status_var.set('Preview ready')
                    except Exception as e:
                        if show_errors:
                            messagebox.showerror('Preview failed', str(e))
                        self.status_var.set('Preview failed')

                self.after(0, update)
            except Exception as e:
                _log_exception('batch preview failed', e)
                if show_errors:
                    self.after(0, lambda: messagebox.showerror('Preview failed', str(e)))
                self.after(0, lambda: self.status_var.set('Preview failed'))
            finally:
                def _finish_preview() -> None:
                    try:
                        self.preview_btn.configure(state='normal')
                    except Exception:
                        pass
                    self._preview_rendering = False
                    if self._preview_dirty:
                        self._preview_dirty = False
                        self._queue_live_preview(delay_ms=150)

                self.after(0, _finish_preview)

        threading.Thread(target=work, daemon=True).start()

    def on_generate(self) -> None:
        self.generate_btn.configure(state='disabled')
        self.status_var.set('Generating batch...')
        self.progress_var.set(0.0)
        self.progress_text_var.set('Progress: 0/0 | ETA 00:00')

        def work() -> None:
            try:
                files = self._image_files_in_folder()
                if len(files) < 3:
                    raise ValueError('Select a folder with at least 3 images.')

                try:
                    per_video = int(self.images_per_video_var.get() or '3')
                except Exception:
                    per_video = 3
                per_video = max(3, min(15, per_video))

                try:
                    requested_videos = int(self.video_count_var.get() or '1')
                except Exception:
                    requested_videos = 1
                requested_videos = max(1, requested_videos)

                file_list = list(files)
                if self.shuffle_var.get():
                    random.shuffle(file_list)

                max_possible = len(file_list) // per_video
                if max_possible <= 0:
                    raise ValueError('Not enough images for the selected Images / Video setting.')

                to_make = min(requested_videos, max_possible)
                font_path = (self.font_path_var.get() or '').strip() or None
                if font_path:
                    fp = Path(font_path)
                    if not fp.exists() or not fp.is_file():
                        raise ValueError('Selected font file not found. Pick a valid .ttf/.otf or clear Font.')

                emoji_path = (self.emoji_path_var.get() or '').strip() or None
                if emoji_path and (not Path(emoji_path).exists() or not Path(emoji_path).is_file()):
                    raise ValueError('Selected emoji image not found. Pick a valid image file or clear Emoji Image.')

                intro_mode = (self.intro_source_var.get() or 'database').strip().lower()
                placement_mode = (self.placement_mode_var.get() or 'custom').strip().lower()

                # Resolve reusable values once per batch run.
                try:
                    edition_font_size = int(self.edition_size_var.get() or '72')
                except Exception:
                    edition_font_size = 72
                try:
                    stroke_width = int(self.stroke_var.get() or '8')
                except Exception:
                    stroke_width = 8
                try:
                    emoji_size = max(24, min(220, int(self.emoji_size_var.get() or 96)))
                except Exception:
                    emoji_size = 96

                db_music_items = db.list_music()
                music_by_id = {m.id: m for m in db_music_items}
                selected_music_id = self._selected_music_id()

                intro_assets = list(self.intro_asset_map.values())
                selected_intro_id = self._selected_intro_id()

                custom_intro_files: list[Path] = []
                if intro_mode == 'custom_folder':
                    if placement_mode == 'safe_zones':
                        raise ValueError('Use Intro Safe Zones requires Intro Source = Database.')
                    custom_intro_files = self._intro_files_in_folder()
                    if not custom_intro_files:
                        raise ValueError(
                            'Custom Intro Folder has no valid videos. Add .mp4/.mov/.mkv/.webm/.avi files.'
                        )

                outputs: list[Path] = []
                started_at = time.perf_counter()
                for i in range(to_make):
                    start = i * per_video
                    chunk = file_list[start : start + per_video]

                    hook, hook_size, hook_drop_down = self._current_hook_payload(consume_random=True)
                    edition_for_video = self._current_edition_text(index=i, consume_random=True)

                    intro_id: str | None = None
                    intro_path: str | None = None
                    safe_intro_id: str | None = None

                    music_id: str | None = None
                    music_path: str | None = None
                    beat_drop_time: float | None = None
                    if selected_music_id == 'random':
                        if db_music_items:
                            m = random.choice(db_music_items)
                            music_path = m.stored_path
                            beat_drop_time = m.beat_drop_time
                        else:
                            music_id = 'random'
                    else:
                        m = music_by_id.get(selected_music_id)
                        if m is not None:
                            music_path = m.stored_path
                            beat_drop_time = m.beat_drop_time
                        else:
                            music_id = selected_music_id

                    if intro_mode == 'custom_folder':
                        intro_path = str(random.choice(custom_intro_files))
                    else:
                        picked_intro = selected_intro_id
                        if placement_mode == 'safe_zones':
                            if picked_intro == 'random':
                                if not intro_assets:
                                    raise ValueError('No intros found in database for safe zones.')
                                it = random.choice(intro_assets)
                            else:
                                it = self.intro_asset_map.get(picked_intro)
                                if it is None:
                                    raise ValueError('Selected intro was not found in database.')
                            intro_path = it.stored_path
                            safe_intro_id = it.id
                        else:
                            if picked_intro == 'random':
                                if intro_assets:
                                    it = random.choice(intro_assets)
                                    intro_path = it.stored_path
                                    safe_intro_id = it.id
                                else:
                                    intro_id = 'random'
                            else:
                                it = self.intro_asset_map.get(picked_intro)
                                if it is not None:
                                    intro_path = it.stored_path
                                    safe_intro_id = it.id
                                else:
                                    intro_id = picked_intro

                    hook_y = self._hook_y_pos
                    edition_y = self._edition_y_pos
                    if placement_mode == 'safe_zones':
                        hook_y, edition_y = self._safe_zone_positions_for_intro(
                            safe_intro_id,
                            hook_text=hook,
                            hook_size=hook_size,
                            hook_drop_down=hook_drop_down,
                            edition_text=edition_for_video,
                            edition_size=edition_font_size,
                        )
                        if hook_y is None or edition_y is None:
                            raise ValueError('Selected intro has no safe zones. Set zones in Intros page first.')

                    opts = GenerateOptions(
                        category='random',
                        music_id=music_id,
                        intro_id=intro_id,
                        intro_path=intro_path,
                        image_paths=[str(p) for p in chunk],
                        font_path=font_path,
                        hook_text=hook,
                        edition_text=edition_for_video,
                        hook_font_size=hook_size,
                        edition_font_size=edition_font_size,
                        stroke_width=stroke_width,
                        hook_x=None,
                        hook_y=hook_y,
                        hook_line_spacing=hook_drop_down,
                        edition_x=None,
                        edition_y=edition_y,
                        music_path=music_path,
                        beat_drop_time=beat_drop_time,
                        emoji_path=emoji_path,
                        emoji_size=emoji_size,
                        emoji_x=self._emoji_x_pos,
                        emoji_y=self._emoji_y_pos,
                        image_count=len(chunk),
                    )
                    outputs.append(generate_video(opts))

                    done = i + 1
                    elapsed = max(0.001, time.perf_counter() - started_at)
                    avg = elapsed / done
                    remaining = max(0.0, avg * (to_make - done))
                    pct = (done / max(1, to_make)) * 100.0
                    eta_txt = self._format_eta(remaining)
                    elapsed_txt = self._format_eta(elapsed)
                    self.after(
                        0,
                        lambda pct=pct, done=done, to_make=to_make, eta_txt=eta_txt, elapsed_txt=elapsed_txt: (
                            self.status_var.set(f'Generating {done}/{to_make}...'),
                            self.progress_var.set(pct),
                            self.progress_text_var.set(f'Progress: {done}/{to_make} | ETA {eta_txt} | Elapsed {elapsed_txt}'),
                        ),
                    )

                if requested_videos > to_make:
                    self.after(
                        0,
                        lambda: messagebox.showinfo(
                            'Batch complete',
                            f'Generated {to_make} videos. Requested {requested_videos}, but only enough images for {to_make}.',
                        ),
                    )
                self.app.current_output = outputs[-1] if outputs else None
                total_elapsed = self._format_eta(time.perf_counter() - started_at)
                self.after(0, lambda: self.progress_var.set(100.0))
                self.after(
                    0,
                    lambda count=len(outputs), total_elapsed=total_elapsed: self.progress_text_var.set(
                        f'Progress: {count}/{count} | ETA 00:00 | Elapsed {total_elapsed}'
                    ),
                )
                self.after(0, lambda: self.status_var.set(f'Done: generated {len(outputs)} video(s).'))
            except Exception as e:
                self.after(0, lambda: messagebox.showerror('Batch generate failed', str(e)))
                self.after(0, lambda: self.status_var.set('Failed'))
            finally:
                self.after(0, lambda: self.generate_btn.configure(state='normal'))

        threading.Thread(target=work, daemon=True).start()

    def open_output_folder(self) -> None:
        try:
            os.startfile(str(paths.generated_dir()))
        except Exception as e:
            messagebox.showerror('Open folder failed', str(e))


class TempCreatePage(tb.Frame):
    def __init__(self, parent: tb.Frame, app: App) -> None:
        super().__init__(parent)
        self.app = app

        self.music_path_var = tb.StringVar(value='')
        self.intro_path_var = tb.StringVar(value='')
        self.beat_drop_var = tb.StringVar(value='3.0')

        self.hook_size_var = tb.StringVar(value='84')
        self.edition_size_var = tb.StringVar(value='72')
        self.stroke_var = tb.StringVar(value='8')

        self.ordered_image_paths: list[str] = []
        self._ordered_drag_iid: str | None = None

        self._preview_photo: PhotoImage | None = None

        tb.Label(self, text='Temporary Generator', font=('Segoe UI', 16, 'bold')).pack(fill=X, pady=(0, 12))

        body = tb.Frame(self)
        body.pack(fill=BOTH, expand=True)

        left = tb.Frame(body)
        left.pack(side=LEFT, fill=BOTH, expand=True)

        right = tb.Frame(body, width=420)
        right.pack(side=LEFT, fill=Y, padx=(12, 0))
        right.pack_propagate(False)

        form = tb.Frame(left)
        form.pack(fill=X)

        def row(label: str, widget: tb.Widget) -> tb.Frame:
            r = tb.Frame(form)
            r.pack(fill=X, pady=6)
            tb.Label(r, text=label, width=18).pack(side=LEFT)
            widget.pack(side=LEFT, fill=X, expand=True)
            return r

        music_row = tb.Frame(form)
        tb.Entry(music_row, textvariable=self.music_path_var).pack(side=LEFT, fill=X, expand=True)
        tb.Button(music_row, text='Pick...', bootstyle='secondary', command=self.pick_temp_music).pack(
            side=LEFT, padx=6
        )
        tb.Button(music_row, text='Clear', bootstyle='warning', command=self.clear_temp_music).pack(side=LEFT)
        row('Music', music_row)

        intro_row = tb.Frame(form)
        tb.Entry(intro_row, textvariable=self.intro_path_var).pack(side=LEFT, fill=X, expand=True)
        tb.Button(intro_row, text='Pick...', bootstyle='secondary', command=self.pick_temp_intro).pack(side=LEFT, padx=6)
        tb.Button(intro_row, text='Clear', bootstyle='warning', command=self.clear_temp_intro).pack(side=LEFT)
        row('Intro', intro_row)

        row('Beat Drop (s)', tb.Entry(form, textvariable=self.beat_drop_var, width=12))

        ordered_wrap = tb.Frame(form)
        self.ordered_tree = tb.Treeview(
            ordered_wrap,
            columns=('idx', 'file'),
            show='headings',
            height=8,
            selectmode='extended',
        )
        self.ordered_tree.heading('idx', text='#')
        self.ordered_tree.heading('file', text='File')
        self.ordered_tree.column('idx', width=40, stretch=False, anchor='center')
        self.ordered_tree.column('file', width=660)

        self.ordered_tree.bind('<ButtonPress-1>', self._on_ordered_drag_start, add=True)
        self.ordered_tree.bind('<ButtonRelease-1>', self._on_ordered_drag_end, add=True)

        ordered_vsb = tb.Scrollbar(ordered_wrap, orient='vertical', command=self.ordered_tree.yview)
        self.ordered_tree.configure(yscrollcommand=ordered_vsb.set)

        ordered_btns = tb.Frame(ordered_wrap)
        tb.Button(ordered_btns, text='Add...', bootstyle='secondary', command=self.add_ordered_images).pack(
            fill=X, pady=2
        )
        tb.Button(ordered_btns, text='Remove', bootstyle='danger', command=self.remove_ordered_images).pack(
            fill=X, pady=2
        )
        tb.Button(ordered_btns, text='Up', bootstyle='secondary', command=self.move_ordered_image_up).pack(
            fill=X, pady=2
        )
        tb.Button(ordered_btns, text='Down', bootstyle='secondary', command=self.move_ordered_image_down).pack(
            fill=X, pady=2
        )
        tb.Button(ordered_btns, text='Clear', bootstyle='warning', command=self.clear_ordered_images).pack(
            fill=X, pady=2
        )

        self.ordered_tree.pack(side=LEFT, fill=BOTH, expand=True)
        ordered_vsb.pack(side=LEFT, fill=Y)
        ordered_btns.pack(side=LEFT, fill=Y, padx=8)
        row('Ordered Images', ordered_wrap)

        self.hook_text = tb.Text(form, height=3)
        self.hook_text.insert('1.0', 'Wallpapers You Will\nDie For')
        row('Hook Text', self.hook_text)

        self.edition_text = tb.Text(form, height=2)
        row('Edition Text', self.edition_text)

        sizes = tb.Frame(form)
        sizes.pack(fill=X, pady=6)
        tb.Label(sizes, text='Hook Size', width=18).pack(side=LEFT)
        tb.Entry(sizes, textvariable=self.hook_size_var, width=8).pack(side=LEFT)
        tb.Label(sizes, text='Edition Size').pack(side=LEFT, padx=(12, 6))
        tb.Entry(sizes, textvariable=self.edition_size_var, width=8).pack(side=LEFT)
        tb.Label(sizes, text='Stroke').pack(side=LEFT, padx=(12, 6))
        tb.Entry(sizes, textvariable=self.stroke_var, width=8).pack(side=LEFT)

        actions = tb.Frame(left)
        actions.pack(fill=X, pady=14)

        self.preview_btn = tb.Button(actions, text='Preview', bootstyle='info', command=self.on_preview)
        self.preview_btn.pack(side=LEFT)
        self.generate_btn = tb.Button(actions, text='Generate', bootstyle='success', command=self.on_generate)
        self.generate_btn.pack(side=LEFT, padx=8)
        tb.Button(actions, text='Open Output Folder', bootstyle='secondary', command=self.open_output_folder).pack(
            side=LEFT, padx=10
        )
        tb.Button(actions, text='Open Video', bootstyle='secondary', command=self.open_video).pack(side=LEFT)
        tb.Button(actions, text='Export...', bootstyle='primary', command=self.export_video).pack(side=LEFT, padx=10)

        self.status_var = tb.StringVar(value='Ready')
        tb.Label(left, textvariable=self.status_var).pack(fill=X)

        self.preview_wrap = tb.Frame(right)
        self.preview_wrap.pack(fill=BOTH, expand=True)
        tb.Label(self.preview_wrap, text='Preview', font=('Segoe UI', 12, 'bold')).pack(anchor='w')
        self.preview_img_label = tb.Label(
            self.preview_wrap,
            text='Click Preview to render the first frame.',
            anchor='center',
        )
        self.preview_img_label.pack(fill=BOTH, expand=True)

        self.refresh_ordered_images_view()

    def refresh(self) -> None:
        self.refresh_ordered_images_view()

    def pick_temp_music(self) -> None:
        initialdir = None
        try:
            initialdir = str(paths.music_dir())
        except Exception:
            initialdir = None

        fp = filedialog.askopenfilename(
            title='Select music',
            initialdir=initialdir,
            filetypes=[('Audio', '*.mp3;*.wav;*.m4a;*.aac;*.flac;*.ogg'), ('All files', '*.*')],
        )
        if not fp:
            return
        self.music_path_var.set(fp)

    def clear_temp_music(self) -> None:
        self.music_path_var.set('')

    def pick_temp_intro(self) -> None:
        initialdir = None
        try:
            initialdir = str(paths.intros_dir())
        except Exception:
            initialdir = None

        fp = filedialog.askopenfilename(
            title='Select intro',
            initialdir=initialdir,
            filetypes=[('Video', '*.mp4;*.mov;*.mkv;*.webm'), ('All files', '*.*')],
        )
        if not fp:
            return
        self.intro_path_var.set(fp)

    def clear_temp_intro(self) -> None:
        self.intro_path_var.set('')

    def refresh_ordered_images_view(self) -> None:
        try:
            t = self.ordered_tree
        except Exception:
            return

        for item in t.get_children():
            t.delete(item)

        for i, p in enumerate(self.ordered_image_paths, start=1):
            try:
                name = Path(p).name
            except Exception:
                name = str(p)
            t.insert('', END, iid=str(i - 1), values=(i, name))

    def _on_ordered_drag_start(self, evt) -> None:
        try:
            iid = self.ordered_tree.identify_row(evt.y)
        except Exception:
            iid = ''
        self._ordered_drag_iid = iid or None

    def _on_ordered_drag_end(self, evt) -> None:
        src_iid = self._ordered_drag_iid
        self._ordered_drag_iid = None
        if not src_iid:
            return

        try:
            dst_iid = self.ordered_tree.identify_row(evt.y)
        except Exception:
            return
        if not dst_iid or dst_iid == src_iid:
            return

        try:
            src = int(src_iid)
            dst = int(dst_iid)
        except Exception:
            return
        if not (0 <= src < len(self.ordered_image_paths)):
            return

        item = self.ordered_image_paths.pop(src)
        if dst > src:
            dst -= 1
        dst = max(0, min(dst, len(self.ordered_image_paths)))
        self.ordered_image_paths.insert(dst, item)
        self.refresh_ordered_images_view()
        try:
            self.ordered_tree.selection_set(str(dst))
        except Exception:
            pass

    def add_ordered_images(self) -> None:
        initialdir = None
        try:
            initialdir = str(paths.images_dir())
        except Exception:
            initialdir = None

        fps = filedialog.askopenfilenames(
            title='Add images',
            initialdir=initialdir,
            filetypes=[('Images', '*.jpg;*.jpeg;*.png;*.webp'), ('All files', '*.*')],
        )
        if not fps:
            return

        for fp in fps:
            if fp not in self.ordered_image_paths:
                self.ordered_image_paths.append(fp)

        if len(self.ordered_image_paths) > 15:
            self.ordered_image_paths = self.ordered_image_paths[:15]
            messagebox.showinfo('Images', 'Maximum 15 images. Extra images were ignored.')

        self.refresh_ordered_images_view()

    def remove_ordered_images(self) -> None:
        sel = getattr(self, 'ordered_tree', None).selection() if hasattr(self, 'ordered_tree') else ()
        if not sel:
            return

        idxs: list[int] = []
        for s in sel:
            try:
                idxs.append(int(s))
            except Exception:
                continue

        for idx in sorted(set(idxs), reverse=True):
            if 0 <= idx < len(self.ordered_image_paths):
                self.ordered_image_paths.pop(idx)

        self.refresh_ordered_images_view()

    def move_ordered_image_up(self) -> None:
        sel = getattr(self, 'ordered_tree', None).selection() if hasattr(self, 'ordered_tree') else ()
        if len(sel) != 1:
            return
        try:
            idx = int(sel[0])
        except Exception:
            return
        if idx <= 0 or idx >= len(self.ordered_image_paths):
            return
        self.ordered_image_paths[idx - 1], self.ordered_image_paths[idx] = (
            self.ordered_image_paths[idx],
            self.ordered_image_paths[idx - 1],
        )
        self.refresh_ordered_images_view()
        try:
            self.ordered_tree.selection_set(str(idx - 1))
        except Exception:
            pass

    def move_ordered_image_down(self) -> None:
        sel = getattr(self, 'ordered_tree', None).selection() if hasattr(self, 'ordered_tree') else ()
        if len(sel) != 1:
            return
        try:
            idx = int(sel[0])
        except Exception:
            return
        if idx < 0 or idx >= len(self.ordered_image_paths) - 1:
            return
        self.ordered_image_paths[idx + 1], self.ordered_image_paths[idx] = (
            self.ordered_image_paths[idx],
            self.ordered_image_paths[idx + 1],
        )
        self.refresh_ordered_images_view()
        try:
            self.ordered_tree.selection_set(str(idx + 1))
        except Exception:
            pass

    def clear_ordered_images(self) -> None:
        self.ordered_image_paths = []
        self.refresh_ordered_images_view()

    def on_preview(self) -> None:
        try:
            self.preview_btn.configure(state='disabled')
        except Exception:
            pass
        self.status_var.set('Rendering preview...')

        def work() -> None:
            try:
                hook = self.hook_text.get('1.0', 'end-1c')
                edition = self.edition_text.get('1.0', 'end-1c')

                intro_path = (self.intro_path_var.get() or '').strip() or None

                opts = GenerateOptions(
                    category='random',
                    intro_id=None,
                    intro_path=intro_path,
                    hook_text=hook,
                    edition_text=edition,
                    hook_font_size=int(self.hook_size_var.get() or '84'),
                    edition_font_size=int(self.edition_size_var.get() or '72'),
                    stroke_width=int(self.stroke_var.get() or '8'),
                )

                png = render_intro_preview(opts)

                def update() -> None:
                    try:
                        photo = PhotoImage(file=str(png))
                        self._preview_photo = photo
                        self.preview_img_label.configure(image=photo, text='')
                        self.status_var.set('Preview ready')
                    except Exception as e:
                        messagebox.showerror('Preview failed', str(e))
                        self.status_var.set('Preview failed')

                self.after(0, update)
            except Exception as e:
                self.after(0, lambda: messagebox.showerror('Preview failed', str(e)))
                self.after(0, lambda: self.status_var.set('Preview failed'))
            finally:
                self.after(0, lambda: self.preview_btn.configure(state='normal'))

        threading.Thread(target=work, daemon=True).start()

    def on_generate(self) -> None:
        self.generate_btn.configure(state='disabled')
        self.status_var.set('Generating...')

        def work() -> None:
            try:
                hook = self.hook_text.get('1.0', 'end-1c')
                edition = self.edition_text.get('1.0', 'end-1c')

                image_paths = list(self.ordered_image_paths)
                if len(image_paths) < 3:
                    raise ValueError('Please select at least 3 images.')
                image_paths = image_paths[:15]

                music_path = (self.music_path_var.get() or '').strip() or None
                intro_path = (self.intro_path_var.get() or '').strip() or None

                if music_path and not Path(music_path).exists():
                    raise ValueError('Selected music file does not exist.')
                if intro_path and not Path(intro_path).exists():
                    raise ValueError('Selected intro file does not exist.')

                beat_raw = (self.beat_drop_var.get() or '').strip()
                beat_drop_time: float | None = None
                if beat_raw:
                    beat_drop_time = float(beat_raw)

                opts = GenerateOptions(
                    category='random',
                    music_id=None,
                    intro_id=None,
                    music_path=music_path,
                    intro_path=intro_path,
                    image_paths=image_paths,
                    hook_text=hook,
                    edition_text=edition,
                    hook_font_size=int(self.hook_size_var.get() or '84'),
                    edition_font_size=int(self.edition_size_var.get() or '72'),
                    stroke_width=int(self.stroke_var.get() or '8'),
                    image_count=len(image_paths),
                    beat_drop_time=beat_drop_time,
                )

                out = generate_video(opts)
                self.app.current_output = out
                self.after(0, lambda: self.status_var.set(f'Done: {out}'))
            except Exception as e:
                self.after(0, lambda: messagebox.showerror('Generate failed', str(e)))
                self.after(0, lambda: self.status_var.set('Failed'))
            finally:
                self.after(0, lambda: self.generate_btn.configure(state='normal'))

        threading.Thread(target=work, daemon=True).start()

    def open_output_folder(self) -> None:
        try:
            os.startfile(str(paths.generated_dir()))
        except Exception as e:
            messagebox.showerror('Open folder failed', str(e))

    def open_video(self) -> None:
        if not self.app.current_output or not Path(self.app.current_output).exists():
            messagebox.showinfo('Open Video', 'Generate a video first.')
            return
        try:
            os.startfile(str(self.app.current_output))
        except Exception as e:
            messagebox.showerror('Open video failed', str(e))

    def export_video(self) -> None:
        if not self.app.current_output or not Path(self.app.current_output).exists():
            messagebox.showinfo('Export', 'Generate a video first.')
            return

        initial = settings.get_last_export_dir()
        dest_dir = filedialog.askdirectory(title='Export to folder', initialdir=str(initial))
        if not dest_dir:
            return

        dest_dir_p = Path(dest_dir)
        try:
            dest_dir_p.mkdir(parents=True, exist_ok=True)
            settings.set_last_export_dir(dest_dir_p)

            src = Path(self.app.current_output)
            dest = dest_dir_p / src.name
            shutil.copyfile(str(src), str(dest))
            messagebox.showinfo('Export', f'Exported to:\n{dest}')
        except Exception as e:
            messagebox.showerror('Export failed', str(e))


def main() -> None:
    def _excepthook(exc_type, exc, tb):
        if isinstance(exc, BaseException):
            _log_exception('unhandled exception', exc)
        try:
            messagebox.showerror('Unhandled Error', f'Unhandled error:\n\n{exc}')
        except Exception:
            pass

    sys.excepthook = _excepthook
    App().mainloop()


if __name__ == '__main__':
    main()

